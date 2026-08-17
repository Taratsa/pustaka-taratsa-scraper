"""Output writers for the Archipelago scraper.

Writes ``books.json`` / ``books.csv`` (with cache-friendly internal
fields like ``_ebext_files`` preserved across runs) and the
``files_manifest.json`` / ``files_manifest.csv`` for downloaded files.
"""

from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Optional

from pustaka.io import (
    stable_field_order,
    write_csv,
    write_json,
)
from scrape_archipelago_aaa import ACCOUNT_ID, UPLOADER_EMAIL

# Keys that are noisy, technically-internal, and should not be persisted
# in ``books.json`` / ``books.csv`` (the cache files).
_NOISY_KEYS = {
    "imagecount",
    "scanner",
    "ppi",
    "ocr_detected_lang",
    "ocr_autonomous",
    "identifier_access",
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
            "language",
            "mediatype",
            "subject",
            "collection",
            "uploader",
            "addeddate",
            "publicdate",
            "identifier_ark",
            "access_restricted_item",
        ],
    )


def write_outputs(
    *,
    out_dir: str,
    meta: Dict[str, Any],
    items: List[Dict[str, Any]],
) -> None:
    """Strip noisy keys, then write books.json + books.csv."""
    os.makedirs(out_dir, exist_ok=True)
    items_out = [_strip_noisy_keys(it) for it in items]
    write_json(
        os.path.join(out_dir, "books.json"),
        {"meta": meta, "books": items_out},
    )
    fieldnames = _csv_fieldnames(items_out)
    csv_rows = [
        _list_to_pipe(_list_to_pipe(dict(b), "subject"), "collection")
        for b in items_out
    ]
    write_csv(os.path.join(out_dir, "books.csv"), csv_rows, fieldnames=fieldnames)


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
        "language",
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
    account_id: Optional[str] = None,
    uploader_email: Optional[str] = None,
) -> None:
    """Write books.json + books.csv incrementally.

    Preserves the cache-friendly internal fields (``_ebext_files`` and
    ``_best_file``) so subsequent runs can load the cache without
    re-fetching from archive.org.
    """
    if meta is None:
        meta = {
            "account_id": account_id or ACCOUNT_ID,
            "uploader_email": uploader_email or UPLOADER_EMAIL,
            "item_count": len(items),
            "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
    write_outputs(out_dir=out_dir, meta=meta, items=items)
