"""Item-search + per-item metadata fetch for the Hyphen— scraper.

Pagination hits archive.org's SPA search backend
(``/services/search/beta/page_production/``) with
``page_type=account_details`` + ``page_target=%40<user>`` + the mediatype
filter encoded as ``filter_map``. The endpoint returns full per-hit
``fields`` (identifier, title, creator, description, date, subject,
licenseurl, item_size, files_count, downloads, addeddate, …) so a
single paginated walk gives us every record we need; no per-identifier
``internetarchive.get_item`` follow-up is required for the cache.
"""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional

import requests

from scrape_hyphen_hyphenation import ACCOUNT_ID, MEDIATYPE_FILTER

LOG = logging.getLogger(__name__)

_PAGE_PRODUCTION_URL = (
    "https://archive.org/services/search/beta/page_production/"
)
# hits_per_page caps at 1000; 600 comfortably covers the largest accounts
# we've seen (516 items at last check) in a single call.
_HITS_PER_PAGE = 600
_REQUEST_TIMEOUT_S = 60

__all__ = [
    "fetch_all_via_spa_api",
    "enrich_item_files",
    "enrich_all_items_files",
    "item_to_row",
    "select_best_file",
]


def _build_filter_map(mediatype: str) -> str:
    """Encode the filter_map JSON the SPA expects."""
    return json.dumps({"mediatype": {mediatype: "inc"}}, separators=(",", ":"))


def fetch_all_via_spa_api(
    *,
    retries: int = 3,
) -> List[Dict[str, Any]]:
    """Paginate the SPA's account_details endpoint and return raw hits.

    Each hit is the dict the SPA receives — caller is responsible for
    converting to a row via :func:`item_to_row`.
    """
    # IMPORTANT: do NOT pre-encode the @ sign. ``requests`` will encode
    # the literal "@" as %40 once when building the URL. Pre-encoding
    # to "%40" ourselves produces "%2540" and the SPA rejects it with
    # HTTP 400. The ACCOUNT_ID already includes the @ as a literal char.
    filter_map = _build_filter_map(MEDIATYPE_FILTER)
    hits: List[Dict[str, Any]] = []
    page = 1

    while True:
        params = {
            "page_type": "account_details",
            "page_target": ACCOUNT_ID,
            "page_elements": '["uploads"]',
            "hits_per_page": _HITS_PER_PAGE,
            "page": page,
            "filter_map": filter_map,
            "sort": "publicdate:desc",
            "aggregations": "false",
            "uid": f"pustaka-{int(time.time())}",
        }
        try:
            resp = requests.get(
                _PAGE_PRODUCTION_URL,
                params=params,
                timeout=_REQUEST_TIMEOUT_S,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            if retries <= 0:
                raise RuntimeError(
                    f"page_production fetch failed (page={page}): {e}"
                ) from e
            LOG.warning("retrying page %d after error: %s", page, e)
            time.sleep(1)
            return fetch_all_via_spa_api(retries=retries - 1)

        uploads = (
            data.get("response", {})
            .get("body", {})
            .get("page_elements", {})
            .get("uploads", {})
        )
        hits_block = uploads.get("hits", {})
        page_hits = hits_block.get("hits", []) or []
        total = hits_block.get("total", 0) or 0

        if not page_hits and not hits:
            LOG.info("no items returned by SPA API")
            return []

        hits.extend(page_hits)
        LOG.info(
            "[search] page %d: %d items (%d/%d total)",
            page,
            len(page_hits),
            len(hits),
            total,
        )

        if len(hits) >= total or len(page_hits) < _HITS_PER_PAGE:
            break
        page += 1
        time.sleep(0.5)

    return hits


def _files_for_identifier(ident: str, retries: int = 2) -> List[Dict[str, Any]]:
    """Fetch the file list for one identifier via archive.org/metadata.

    Returns a list of dicts with at least ``name`` + ``format``; returns
    ``[]`` on failure. Uses the lightweight JSON endpoint (no
    ``internetarchive`` SDK dependency for this single call).
    """
    url = f"https://archive.org/metadata/{ident}"
    last_err: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            resp = requests.get(url, timeout=_REQUEST_TIMEOUT_S)
            resp.raise_for_status()
            data = resp.json()
            return [f for f in (data.get("files") or []) if isinstance(f, dict)]
        except Exception as e:
            last_err = e
            time.sleep(0.5 * (attempt + 1))
    LOG.warning("metadata fetch failed for %s: %s", ident, last_err)
    return []


def enrich_item_files(
    row: Dict[str, Any], *, retries: int = 2
) -> Dict[str, Any]:
    """Attach the file list (``_files``, ``_best_file``) to a row in place.

    The SPA's hit payload doesn't include file names — we need those to
    pick a downloadable PDF/EPUB. One ``archive.org/metadata/<ident>``
    call per item is sufficient (and bounded — 516 sequential calls).
    """
    ident = row.get("archive_identifier")
    if not ident:
        row["_files"] = []
        row["_ebext_files"] = []
        row["_best_file"] = {}
        return row

    files = _files_for_identifier(ident, retries=retries)
    row["_files"] = files

    ebext_files: List[Dict[str, Any]] = []
    for f in files:
        name = f.get("name", "")
        if not (
            name.lower().endswith(".pdf") or name.lower().endswith(".epub")
        ):
            continue
        ebext_files.append(
            {
                "name": name,
                "format": f.get("format", ""),
                "source": f.get("source", ""),
                "length": f.get("length") or "",
                "title": f.get("title") or "",
            }
        )
    row["_ebext_files"] = ebext_files
    row["_best_file"] = select_best_file(ebext_files)
    return row


def enrich_all_items_files(
    rows: List[Dict[str, Any]],
    *,
    retries: int = 2,
    max_workers: int = 4,
) -> List[Dict[str, Any]]:
    """Parallel version of :func:`enrich_item_files`."""
    total = len(rows)
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(enrich_item_files, row, retries=retries): row
            for row in rows
        }
        for i, future in enumerate(as_completed(futures), start=1):
            row = futures[future]
            try:
                future.result()
            except Exception as e:
                LOG.warning(
                    "[%d/%d] %s file fetch error: %s",
                    i,
                    total,
                    row.get("archive_identifier"),
                    e,
                )
                row.setdefault("_files", [])
                row.setdefault("_ebext_files", [])
                row.setdefault("_best_file", {})
    return rows


def select_best_file(ebext_files: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Pick the best PDF/EPUB from a list of file entries.

    archive.org exposes two PDF formats for most scanned items:
      - ``Image Container PDF`` (source = original, scanned image,
        often 100+ MB, no text layer)
      - ``Additional Text PDF`` (source = derivative, OCR'd text
        PDF, typically 1–10 MB, text-searchable)

    For Calibre ingestion the text PDF is preferred: smaller, faster
    to load, and text-searchable. EPBs / EPUBs are preferred next
    (when ``source == original``). The original scanned PDF is the
    last resort.

    Skips: ``ACS Encrypted PDF`` (DRM-restricted).
    """
    rank = {
        "Additional Text PDF": 3,
        "Text PDF": 3,
        "Text EPUB": 2,
    }
    best: Dict[str, Any] = {}
    best_rank = -1
    for f in ebext_files:
        format_ = f.get("format", "")
        if format_ == "ACS Encrypted PDF":
            continue
        # Higher rank wins. PDF/EPUB files rank above other formats.
        r = rank.get(format_, 1 if f.get("source") == "original" else 0)
        if r > best_rank:
            best = f
            best_rank = r
    return best


def item_to_row(hit: Dict[str, Any]) -> Dict[str, Any]:
    """Convert one SPA hit to a flat row dict.

    Includes the canonical archive.org URL fields so downstream tooling
    (e.g. the Archipelago output pattern, the pustaka-taratsa-scraper
    embedding pipeline) can treat the result the same as rows from the
    Archipelago scraper.
    """
    f = hit.get("fields") or {}
    ident = f.get("identifier", "")

    subject = f.get("subject") or []
    if isinstance(subject, str):
        subject = [s.strip() for s in subject.split(",") if s.strip()]

    creator = f.get("creator") or ""
    if isinstance(creator, list):
        creator = ", ".join(str(c) for c in creator)

    collection = f.get("collection") or []
    if isinstance(collection, str):
        collection = [c.strip() for c in collection.split(",") if c.strip()]

    row: Dict[str, Any] = {
        "archive_identifier": ident,
        "archive_url": f"https://archive.org/details/{ident}",
        "cover_url": f"https://archive.org/services/img/{ident}",
        "download_url": f"https://archive.org/download/{ident}",
        "title": f.get("title", ""),
        "creator": creator,
        "date": f.get("date", ""),
        "year": f.get("year", ""),
        "description": f.get("description", ""),
        "subject": subject,
        "collection": collection,
        "mediatype": f.get("mediatype", ""),
        "language": f.get("language", ""),
        "licenseurl": f.get("licenseurl", ""),
        "item_size": f.get("item_size", ""),
        "files_count": f.get("files_count", ""),
        "downloads": f.get("downloads", ""),
        "addeddate": f.get("addeddate", ""),
        "publicdate": f.get("publicdate", ""),
        "indexflag": f.get("indexflag", ""),
        # Files are filled in by enrich_item_files().
        "_files": [],
        "_ebext_files": [],
        "_best_file": {},
    }
    return row
