"""Output writers for the Hyphen— scraper.

Writes ``books.json`` / ``books.csv`` (with cache-friendly internal
fields like ``_ebext_files`` preserved across runs) and the
``files_manifest.json`` / ``files_manifest.csv`` for downloaded files.
"""

from __future__ import annotations

import re
import os
import time
from typing import Any, Dict, List, Optional

from pustaka.io import (
    stable_field_order,
    write_csv,
    write_json,
)

from scrape_hyphen_hyphenation import ACCOUNT_ID, MEDIATYPE_FILTER, PUBLISHER


def build_tags(item: Dict[str, Any]) -> List[str]:
    """Build the consolidated Calibre-style tag list for one row.

    Union of ``subject`` + ``collection`` (the two list-typed fields
    that already exist per item), plus the source account URL as a
    provenance tag. Deduped case-insensitively so Calibre's tag table
    doesn't end up with ``Indonesia`` and ``indonesia`` as separate
    entries. First occurrence wins — preserves the original
    source-facet casing.
    """
    seen: Dict[str, str] = {}
    for key in ("subject", "collection"):
        val = item.get(key)
        if isinstance(val, str):
            candidates = [val]
        elif isinstance(val, list):
            candidates = [str(v) for v in val]
        else:
            continue
        # a single entry may be one long comma-joined string
        candidates = [part for c in candidates for part in str(c).split(",")]
        for c in candidates:
            tag = c.strip()
            if not tag:
                continue
            # archive.org house collections and per-user favourites
            # ('fav-<user>') are not topical tags -- they flooded every
            # book's tag list on the first uploads.
            low = tag.lower()
            if (
                low.startswith("fav-")
                or low.startswith("booksbylanguage")
                or low in ("opensource", "community", "inlibrary", "printdisabled")
            ):
                continue
            seen.setdefault(tag.lower(), tag)
    # Drop subject entries that merely restate the title or author --
    # uploaders often paste both into the subject field.
    def _norm(value):
        return re.sub(r"[^a-z0-9 ]+", " ", str(value or "").lower()).strip()

    _skip = {_norm(item.get("title")), _norm(item.get("creator"))} - {""}
    if _skip:
        seen = {k: v for k, v in seen.items() if k not in _skip}

    # Drop subject entries that restate the title or the author, and split
    # comma-joined subject strings into individual terms.
    def _norm(value):
        return re.sub(r"[^a-z0-9 ]+", " ", str(value or "").lower()).strip()

    title_n = _norm(item.get("title"))
    creator_n = _norm(item.get("creator"))
    cleaned = {}
    for key, value in seen.items():
        key_n = _norm(value)
        if not key_n:
            continue
        if key_n in (title_n, creator_n):
            continue
        if len(key_n) >= 12 and title_n and (key_n in title_n or title_n in key_n):
            continue
        if creator_n and len(key_n) >= 6 and key_n in creator_n:
            continue
        term_tokens = set(key_n.split())
        title_tokens = set(title_n.split())
        if len(term_tokens) >= 3 and title_tokens:
            if len(term_tokens & title_tokens) / len(term_tokens) >= 0.6:
                continue
        term_words = key_n.split()
        title_words = title_n.split()
        if len(term_words) >= 3 and len(title_words) >= 3:
            if term_words[:3] == title_words[:3]:
                continue
        cleaned[key] = value
    seen = cleaned

    # Provenance tag: shared by every book in this scraper account, but
    # useful as a filter/shelf axis in Calibre-Web so users can list all
    # books from this source. Goes through the same dedup map so it
    # never appears twice.
    _PROVENANCE = f"https://archive.org/details/{ACCOUNT_ID}"
    seen.setdefault(_PROVENANCE.lower(), _PROVENANCE)
    return list(seen.values())


# Keys that are noisy, technically-internal, and should not be persisted
# in ``books.json`` / ``books.csv`` (the cache files).
_NOISY_KEYS = {
    "_files",
    "licenseurl",  # captured at item level, doesn't help per-row
    "item_size",
    "files_count",
    "downloads",
    "year",
    "indexflag",
}


def _strip_noisy_keys(item: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(item)
    for k in _NOISY_KEYS:
        out.pop(k, None)
    return out


def _list_to_pipe(row: Dict[str, Any], key: str) -> Dict[str, Any]:
    """Replace any list-typed value at ``key`` with a ``|``-joined string."""
    val = row.get(key)
    if isinstance(val, list):
        row[key] = "|".join(str(v) for v in val)
    return row


def _csv_fieldnames(items: List[Dict[str, Any]]) -> List[str]:
    return stable_field_order(
        items,
        preferred=[
            "archive_identifier",
            "archive_url",
            "title",
            "description",
            "creator",
            "date",
            "mediatype",
            "subject",
            "collection",
            "tags",
            "addeddate",
            "publicdate",
        ],
    )

def write_outputs(
    *,
    out_dir: str,
    meta: Dict[str, Any],
    items: List[Dict[str, Any]],
) -> None:
    """Strip noisy keys, compute consolidated tags, write books.json + books.csv."""
    os.makedirs(out_dir, exist_ok=True)
    items_out: List[Dict[str, Any]] = []
    for raw in items:
        stripped = _strip_noisy_keys(raw)
        # tags is derived from subject+collection; only attached on output
        # so the cached books.json doesn't carry a stale snapshot.
        stripped["tags"] = build_tags(raw)
        items_out.append(stripped)

    write_json(
        os.path.join(out_dir, "books.json"),
        {"meta": meta, "books": items_out},
    )
    fieldnames = _csv_fieldnames(items_out)
    csv_rows = [
        _list_to_pipe(_list_to_pipe(_list_to_pipe(dict(b), "subject"), "collection"), "tags")
        for b in items_out
    ]
    write_csv(os.path.join(out_dir, "books.csv"), csv_rows, fieldnames=fieldnames)


def _calibre_published(date_raw: str) -> str:
    """Reduce an ISO timestamp to ``YYYY-MM-DD`` for Calibre's ``published`` col."""
    if not date_raw:
        return ""
    # ISO: "1955-01-01T00:00:00Z" or "1955-01-01"
    return date_raw[:10] if len(date_raw) >= 10 else ""


def _calibre_languages(item: Dict[str, Any]) -> str:
    """Calibre's ``languages`` column expects comma-joined ISO 639-1 codes.

    archive.org gives full-language names (e.g. ``Indonesian``). We map
    the common ones to ISO codes; anything unrecognized is dropped — a
    blank ``languages`` is more honest than a wrong code.
    """
    _MAP = {
        "indonesian": "id",
        "english": "en",
        "javanese": "jv",
        "malay": "ms",
        "dutch": "nl",
    }
    raw = item.get("language")
    if isinstance(raw, list):
        names = [str(v).strip() for v in raw]
    elif isinstance(raw, str):
        names = [raw.strip()]
    else:
        return ""
    codes = [_MAP[n.lower()] for n in names if n.lower() in _MAP]
    return ", ".join(codes)

def write_calibre_import(*, out_dir: str, items: List[Dict[str, Any]]) -> None:
    """Emit ``calibre_import.csv`` for Calibre's bulk-add-from-CSV feature.

    The CSV targets Calibre's "Add books → From CSV" GUI flow (which
    writes into the same ``metadata.db`` that Calibre-Web reads from).
    Format notes:
      - ``tags`` is the standard built-in field, NOT ``#tags`` (the
        ``#`` prefix makes it a custom column and Calibre would map it
        to a missing custom column, silently dropping the values).
      - Tags are comma-separated (Calibre's standard CSV dialect for
        multi-value fields). None of our tags contain commas, so this
        is unambiguous; if that ever changes, switch to a tab-delimited
        outer CSV.
      - ``identifier:archive.org`` is the standard way to record an
        external ID so re-imports dedup.
    """
    os.makedirs(out_dir, exist_ok=True)
    fields = [
        "title",
        "authors",
        "tags",
        "publisher",
        "published",
        "languages",
        "rating",
        "cover_url",
        "comments",
        "identifier:archive.org",
    ]
    rows: List[Dict[str, Any]] = []
    for raw in items:
        tags = build_tags(raw)
        creator = str(raw.get("creator") or "").strip()
        rows.append(
            {
                "title": str(raw.get("title") or raw.get("archive_identifier") or ""),
                "authors": creator,
                "tags": ",".join(tags),
                "publisher": PUBLISHER if not raw.get("creator") else creator,
                "published": _calibre_published(str(raw.get("date") or "")),
                "languages": _calibre_languages(raw),
                "rating": "",
                "cover_url": str(raw.get("cover_url") or ""),
                "comments": str(raw.get("description") or ""),
                "identifier:archive.org": str(raw.get("archive_identifier") or ""),
            }
        )
    write_csv(os.path.join(out_dir, "calibre_import.csv"), rows, fieldnames=fields)


def write_files_manifest(
    *,
    files_dir: str,
    manifest: List[Dict[str, Any]],
) -> None:
    """Write files_manifest.json + files_manifest.csv."""
    os.makedirs(files_dir, exist_ok=True)
    write_json(os.path.join(files_dir, "files_manifest.json"), manifest)

    fields = [
        "archive_identifier",
        "title",
        "creator",
        "date",
        "mediatype",
        "source_url",
        "file_path",
        "file_format",
        "status",
        "error",
    ]
    write_csv(
        os.path.join(files_dir, "files_manifest.csv"), manifest, fieldnames=fields
    )


def flush_outputs(
    out_dir: str,
    items: List[Dict[str, Any]],
    manifest: List[Dict[str, Any]],
    *,
    meta: Optional[Dict[str, Any]] = None,
) -> None:
    """Write books.json + books.csv + calibre_import.csv with the canonical meta envelope."""
    if meta is None:
        meta = {
            "account_id": ACCOUNT_ID,
            "mediatype_filter": MEDIATYPE_FILTER,
            "item_count": len(items),
            "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
    write_outputs(out_dir=out_dir, meta=meta, items=items)
    write_calibre_import(out_dir=out_dir, items=items)
