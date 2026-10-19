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

from scrape_arsip_bawah_tanah import (
    ACCOUNT_ID,
    MEDIATYPE_FILTER,
    UPLOADER_EMAIL,
)

LOG = logging.getLogger(__name__)

_REQUEST_TIMEOUT_S = 60
# Every key item_to_row() consumes, projected so the listing stays
# small and the row shape is pinned against silent API drift.
_SEARCH_FIELDS = [
    "identifier",
    "title",
    "creator",
    "date",
    "year",
    "description",
    "subject",
    "collection",
    "mediatype",
    "language",
    "licenseurl",
    "item_size",
    "files_count",
    "downloads",
    "addeddate",
    "publicdate",
    "indexflag",
]

__all__ = [
    "fetch_all_via_search_api",
    "enrich_item_files",
    "enrich_all_items_files",
    "item_to_row",
    "select_best_file",
]


def fetch_all_via_search_api(
    *,
    retries: int = 3,
) -> List[Dict[str, Any]]:
    """List the account's items via the official ``internetarchive`` lib.

    The ``uploader`` Solr field holds the account's **email**, not the
    ``@handle`` — one paginated query replaces the private
    ``page_production`` SPA endpoint this project used before (verified
    2026-10-19: exact account-page count, 170/170, in under 2s).

    Returns raw Solr docs; the caller converts rows via
    :func:`item_to_row`. Sorted by ``publicdate`` desc to match the old
    SPA listing; if the sort parameter is rejected by the API the
    attempt is retried without it, so a format change degrades to
    default order instead of failing the run.
    """
    import internetarchive as ia

    query = 'uploader:"%s" AND mediatype:%s' % (UPLOADER_EMAIL, MEDIATYPE_FILTER)
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            sorts = ["publicdate desc"] if attempt == 1 else None
            search = ia.search_items(query, fields=_SEARCH_FIELDS, sorts=sorts)
            hits = [dict(hit) for hit in search]
            expected = search.num_found
            if len(hits) != expected:
                raise RuntimeError(
                    "iterated %d hits but num_found=%d" % (len(hits), expected)
                )
            LOG.info(
                "search returned %d items (account-page count: %d)",
                len(hits),
                expected,
            )
            return hits
        except Exception as exc:
            last_err = exc
            LOG.warning("search attempt %d/%d failed: %s", attempt, retries, exc)
            time.sleep(1)
    raise RuntimeError(
        "search_items failed after %d attempts: %s" % (retries, last_err)
    )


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
    best_rank = 0  # 0 = no acceptable file found
    for f in ebext_files:
        format_ = f.get("format", "")
        if format_ == "ACS Encrypted PDF":
            continue
        r = rank.get(format_)
        if r is None:
            # Unlisted format: only PDF/EPUB-family originals qualify.
            # (A bare "source == original" fallback once picked a SubRip
            # subtitle file as the book's best file.)
            is_book = "pdf" in format_.lower() or "epub" in format_.lower()
            r = 1 if is_book else 0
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
    # The SPA wrapped Solr docs in an {"fields": {...}} envelope; the
    # advancedsearch API (internetarchive lib) returns the doc flat —
    # accept both so rows work with either listing backend.
    f = hit.get("fields") or hit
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
