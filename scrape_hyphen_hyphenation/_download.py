"""Per-item download + PDF metadata embed for the Hyphen— scraper.

The downloader speaks archive.org's CDN directly
(``/download/<ident>/<file>``) and embeds PDF metadata through
:mod:`pustaka.pdf`. Chunked download + ``.part``/``.tmp`` cleanup
comes from :func:`pustaka.http.download_to_path`.

Best-file selection lives in
:func:`scrape_hyphen_hyphenation._search.select_best_file` so the same
logic is reused by the per-item ``enrich`` step.
"""

from __future__ import annotations

import re
import logging
import os
import urllib.parse
from typing import Any, Dict, Optional

from pustaka.epub import embed_epub_metadata
from pustaka.http import download_to_path
from pustaka.pdf import embed_pdf_metadata

from scrape_hyphen_hyphenation import PUBLISHER
from scrape_hyphen_hyphenation._output import build_tags

LOG = logging.getLogger(__name__)


def _build_subject_string(
    *,
    subjects,
    creator: str,
    date: str,
    title: str = "",
) -> str:
    """Return the PDF /Subject value.

    Calibre-Web imports /Subject as TAGS and splits it on commas, so this
    must be the item's real subject list -- never the description. The
    description belongs in dc:description (the book blurb); feeding it
    here turned a whole paragraph into the tag list.
    """
    def _norm(value):
        return re.sub(r"[^a-z0-9 ]+", " ", str(value or "").lower()).strip()

    title_n = _norm(title)
    creator_n = _norm(creator)
    seen = {}
    for raw in subjects or []:
        # a subject entry may be one long comma-joined string
        for part in str(raw).split(","):
            tag = part.strip()
            if not tag:
                continue
            tag_n = _norm(tag)
            if not tag_n:
                continue
            if tag_n in (title_n, creator_n):
                continue
            # drop title/author echoes ("Title: subtitle", "Author name")
            if len(tag_n) >= 12 and title_n and (tag_n in title_n or title_n in tag_n):
                continue
            if creator_n and len(tag_n) >= 6 and tag_n in creator_n:
                continue
            # a term that is mostly made of title words is a title echo
            term_tokens = set(tag_n.split())
            title_tokens = set(title_n.split())
            if len(term_tokens) >= 3 and title_tokens:
                if len(term_tokens & title_tokens) / len(term_tokens) >= 0.6:
                    continue
            # a term that opens with the same words as the title is a
            # title echo ("Sejarah Gerakan Buruh Indonesia: Dari Tahun ...")
            term_words = tag_n.split()
            title_words = title_n.split()
            if len(term_words) >= 3 and len(title_words) >= 3:
                if term_words[:3] == title_words[:3]:
                    continue
            seen.setdefault(tag_n, tag)
    if seen:
        return ", ".join(list(seen.values())[:12])
    if creator:
        return creator
    return PUBLISHER


def _embed_pdf(
    path: str,
    *,
    title: str,
    author: str,
    publisher: str,
    date: str,
    subject: str,
    keywords: str,
    description: str = "",
    backup: bool = False,
) -> None:
    try:
        if path.lower().endswith(".epub"):
            embed_epub_metadata(
                path,
                title=title,
                author=author,
                subject=subject,
                description=description,
                keywords=keywords,
                publisher=publisher if publisher else PUBLISHER,
                publication_date=date,
                backup=backup,
            )
        else:
            embed_pdf_metadata(
                path,
                title=title,
                author=author,
                subject=subject,
                description=description,
                keywords=keywords,
                publisher=publisher if publisher else PUBLISHER,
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
    return file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""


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
        "mediatype": item.get("mediatype", ""),
        "source_url": source_url,
        "file_path": file_path,
        "file_format": _file_format(best_file.get("name", "")) if best_file else None,
    }


def download_single(
    *,
    item: Dict[str, Any],
    files_dir: str,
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
    # Use the combined subject+collection tags for the PDF /Keywords
    # field so Calibre's drag-drop PDF reader picks up the full tag
    # list (not just archive.org subject). Calibre's PDF metadata
    # reader splits /Keywords on commas, same as the CSV import.
    keywords = ", ".join(build_tags(item))
    description = str(item.get("description") or "")
    best_file = item.get("_best_file") or {}
    # /Subject becomes Calibre-Web TAGS -- keep it to real subjects.
    subject_str = _build_subject_string(
        subjects=item.get("subject") or [], creator=creator, date=date, title=title
    )
    if not best_file:
        LOG.warning(
            "%d/%d %s -> no accessible PDF/EPUB",
            index,
            total,
            identifier,
        )
        row = _base_row(item, source_url=None, file_path=None)
        row.update(
            {
                "status": "failed",
                "error": "no accessible PDF/EPUB (missing or restricted)",
            }
        )
        return row

    file_name = best_file["name"]
    safe_name = file_name.replace(" ", "_")
    dest = os.path.join(files_dir, f"{identifier}_{safe_name}")
    source_url = _source_url(identifier, file_name)

    # Already downloaded?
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
                publisher=PUBLISHER,
                date=date,
                subject=subject_str,
                keywords=keywords,
                description=description,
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
            publisher=PUBLISHER,
            date=date,
            subject=subject_str,
            keywords=keywords,
            description=description,
            backup=embed_backup,
        )
    return row
