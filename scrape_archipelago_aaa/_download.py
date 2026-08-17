"""Per-item download + PDF metadata embed for the Archipelago scraper.

The downloader is local because it speaks archive.org's CDN directly
(``/download/<ident>/<file>``) and embeds PDF metadata through
``pustaka.pdf``. The chunked download + .part/.tmp cleanup comes from
``pustaka.http.download_to_path``.
"""

from __future__ import annotations

import logging
import os
import urllib.parse
from typing import Any, Dict, Optional

from pustaka.epub import embed_epub_metadata
from pustaka.http import download_to_path
from pustaka.pdf import embed_pdf_metadata

LOG = logging.getLogger(__name__)


def _build_subject_string(
    *,
    description: str,
    publisher: str,
    date: str,
    default_publisher: str,
) -> str:
    """Pick a sensible subject string from the available item metadata."""
    if description and description not in ("-", "", "None"):
        return description
    if publisher:
        return f"{publisher} · {date}" if date else publisher
    if date:
        return f"{default_publisher} · {date}"
    return default_publisher


def _embed_pdf(
    path: str,
    *,
    title: str,
    author: str,
    publisher: str,
    date: str,
    subject: str,
    keywords: str,
    default_publisher: str,
    backup: bool = False,
) -> None:
    try:
        if path.lower().endswith(".epub"):
            embed_epub_metadata(
                path,
                title=title,
                author=author,
                subject=subject,
                keywords=keywords,
                publisher=publisher if publisher else default_publisher,
                publication_date=date,
                backup=backup,
            )
        else:
            embed_pdf_metadata(
                path,
                title=title,
                author=author,
                subject=subject,
                keywords=keywords,
                publisher=publisher if publisher else default_publisher,
                creation_date=date,
                write_xmp=True,
                backup=backup,
            )
        LOG.info("embedded metadata into %s", os.path.basename(path))
    except Exception as e:
        LOG.error("metadata embed failed for %s: %s", os.path.basename(path), e)


def _source_url(identifier: str, file_name: str) -> str:
    return f"https://archive.org/download/{identifier}/{urllib.parse.quote(file_name)}"


def _file_format(file_name: str) -> str:
    return file_name.rsplit(".", 1)[-1] if "." in file_name else "pdf"


def _base_row(
    item: Dict[str, Any], *, source_url: Optional[str], file_path: Optional[str]
) -> Dict[str, Any]:
    """Build the common fields of a manifest row for one item."""
    identifier = item["archive_identifier"]
    best_file = item.get("_best_file") or {}
    return {
        "archive_identifier": identifier,
        "title": str(item.get("title") or identifier),
        "creator": str(item.get("creator") or ""),
        "date": str(item.get("date") or ""),
        "language": str(item.get("language") or ""),
        "mediatype": item.get("mediatype", ""),
        "source_url": source_url,
        "file_path": file_path,
        "file_format": _file_format(best_file.get("name", "")) if best_file else None,
    }


def download_single(
    *,
    item: Dict[str, Any],
    files_dir: str,
    default_publisher: str,
    embed_metadata: bool,
    embed_backup: bool,
    index: int,
    total: int,
    skip_embed_on_cache: bool = False,
) -> Optional[Dict[str, Any]]:
    """Download (and optionally embed metadata for) one item's best file."""
    identifier = item["archive_identifier"]
    title = str(item.get("title") or identifier)
    creator = str(item.get("creator") or "")
    date = str(item.get("date") or "")
    publisher = str(item.get("publisher") or "")
    subject_list = item.get("subject") or []
    keywords = ", ".join(str(s) for s in subject_list if s)
    description = str(item.get("description") or "")
    restricted = item.get("access_restricted_item") == "true"
    best_file = item.get("_best_file") or {}

    subject_str = _build_subject_string(
        description=description,
        publisher=publisher,
        date=date,
        default_publisher=default_publisher,
    )

    if not best_file:
        LOG.warning(
            "%d/%d %s -> no accessible PDF/EPUB (restricted=%s)",
            index,
            total,
            identifier,
            restricted,
        )
        row = _base_row(item, source_url=None, file_path=None)
        row.update(
            {
                "status": "failed",
                "error": "no accessible PDF/EPUB (encrypted or missing)",
            }
        )
        return row

    file_name = best_file["name"]
    safe_name = file_name.replace(" ", "_")
    dest = os.path.join(files_dir, f"{identifier}_{safe_name}")
    source_url = _source_url(identifier, file_name)

    # Already downloaded?
    # Already downloaded — short-circuit when caller asked to skip embedded
    # refresh (--skip-embed-on-cache). The main loop reads this from the
    # ``skip_embed_on_cache`` arg; we also force a no-op embed if the manifest
    # already records this exact file as ``skipped`` AND the user has run
    # --skip-embed-on-cache on a previous invocation. This avoids spending
    # O(file size) time re-embedding metadata on every cache hit.
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        row = _base_row(item, source_url=source_url, file_path=dest)
        row["status"] = "skipped"
        row["error"] = None
        LOG.info(
            "%d/%d %s -> %s (skipped)", index, total, identifier, os.path.basename(dest)
        )
        if (
            not skip_embed_on_cache
            and embed_metadata
            and dest.lower().endswith((".pdf", ".epub"))
        ):
            _embed_pdf(
                dest,
                title=title,
                author=creator,
                publisher=publisher,
                date=date,
                subject=subject_str,
                keywords=keywords,
                default_publisher=default_publisher,
                backup=embed_backup,
            )
        return row

    # Fresh download
    try:
        download_to_path(source_url, dest, timeout_s=60, retries=2, backoff_s=0.5)
    except Exception as e:
        LOG.error("%d/%d %s download failed: %s", index, total, identifier, e)
        row = _base_row(item, source_url=source_url, file_path=None)
        row["status"] = "failed"
        row["error"] = str(e)
        return row

    row = _base_row(item, source_url=source_url, file_path=dest)
    row["status"] = "downloaded"
    row["error"] = None
    LOG.info("%d/%d %s -> %s", index, total, identifier, os.path.basename(dest))
    if embed_metadata and dest.lower().endswith((".pdf", ".epub")):
        _embed_pdf(
            dest,
            title=title,
            author=creator,
            publisher=publisher,
            date=date,
            subject=subject_str,
            keywords=keywords,
            default_publisher=default_publisher,
            backup=embed_backup,
        )
    return row
