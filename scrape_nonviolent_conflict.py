#!/usr/bin/env python3
"""Scrape the Indonesian resource collection from nonviolent-conflict.org.

The Resource Library is a WordPress page backed by FacetWP. The selected
language currently contains sixteen records across two pages. This scraper
uses the server-rendered FacetWP pages, so it does not need a browser or the
FacetWP refresh endpoint. PDF links are downloaded and receive PDF Info + XMP
metadata; film and external-link records remain metadata-only.
"""

from __future__ import annotations

import argparse
import html
import json
import logging
import os
import re
import time
from html.parser import HTMLParser
from json import JSONDecoder
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote, unquote, urljoin, urlparse

from pustaka.cli import add_http_args, add_out_dir_args
from pustaka.config import get_layout
from pustaka.http import download_to_path, http_get_text
from pustaka.io import slugify, stable_field_order, write_csv, write_json
from pustaka.manifest import BookRecord, Status, write_manifest
from pustaka.parallel import run_parallel
from pustaka.pdf import embed_pdf_metadata
from pustaka.progress import iter_with_progress

LOG = logging.getLogger(__name__)

BASE_URL = "https://www.nonviolent-conflict.org"
LIBRARY_URL = f"{BASE_URL}/resource-library/"
LANGUAGE_SLUG = "bahasa-indonesia"
LANGUAGE_LABEL = "Bahasa Indonesia"
TEMPLATE_NAME = "resource_library"
PUBLISHER = "International Center on Nonviolent Conflict"
SUBJECT = "Civil resistance"
PROVENANCE_TAG = f"{LIBRARY_URL}?fwp_language={LANGUAGE_SLUG}"

_LAYOUT = get_layout("nonviolent_conflict")
DEFAULT_OUT_DIR = _LAYOUT.out_dir
DEFAULT_FILES_DIR = _LAYOUT.files_dir


# ---------------------------------------------------------------------------
# Small HTML / metadata helpers


def _clean_text(value: str) -> str:
    return " ".join(html.unescape(value).split())


def _clean_multiline(value: str) -> str:
    """Normalize captured HTML text while preserving paragraph boundaries."""
    out: List[str] = []
    for raw_line in html.unescape(value).splitlines():
        line = " ".join(raw_line.split())
        if line:
            out.append(line)
        elif out and out[-1] != "":
            out.append("")
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


def _description_paragraphs(value: str) -> List[List[str]]:
    paragraphs: List[List[str]] = []
    for block in re.split(r"\n\s*\n", value.strip()):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if lines:
            paragraphs.append(lines)
    return paragraphs


def _strip_year_suffix(value: str) -> str:
    return re.sub(r"[\s,.;—-]+(?:19|20)\d{2}\s*$", "", value).strip(" ,.;—-")


_MONTHS = {
    "january": "01",
    "february": "02",
    "march": "03",
    "april": "04",
    "may": "05",
    "june": "06",
    "july": "07",
    "august": "08",
    "september": "09",
    "october": "10",
    "november": "11",
    "december": "12",
    "jan": "01",
    "feb": "02",
    "mar": "03",
    "apr": "04",
    "jun": "06",
    "jul": "07",
    "aug": "08",
    "sep": "09",
    "sept": "09",
    "oct": "10",
    "nov": "11",
    "dec": "12",
}
_MONTH_PATTERN = "(?:" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + ")"


def _date_from_line(value: str) -> str:
    """Return an ISO year, month, or day date found in one metadata line."""
    line = _clean_text(value)
    full = re.search(
        rf"\b({_MONTH_PATTERN})\s+(\d{{1,2}}),\s*((?:19|20)\d{{2}})\b",
        line,
        flags=re.IGNORECASE,
    )
    if full:
        month = _MONTHS[full.group(1).lower()]
        return f"{full.group(3)}-{month}-{int(full.group(2)):02d}"
    month = re.search(
        rf"\b({_MONTH_PATTERN})\s+((?:19|20)\d{{2}})\b",
        line,
        flags=re.IGNORECASE,
    )
    if month:
        return f"{month.group(2)}-{_MONTHS[month.group(1).lower()]}"
    year = re.search(r"\b((?:19|20)\d{2})\b", line)
    return year.group(1) if year else ""
def _publisher_name(value: str) -> str:
    """Reduce a publication/date line to a useful publisher label."""
    line = _clean_text(value)
    lower = line.lower()
    if not line or re.fullmatch(r"(?:19|20)\d{2}", line):
        return ""
    if "edition" in lower and re.search(r"(?:19|20)\d{2}", line):
        return ""
    line = re.sub(
        rf"\s*,?\s*{_MONTH_PATTERN}\s+\d{{1,2}},\s*(?:19|20)\d{{2}}\s*$",
        "",
        line,
        flags=re.IGNORECASE,
    )
    line = re.sub(
        rf"\s*,?\s*{_MONTH_PATTERN}\s+(?:19|20)\d{{2}}\s*$",
        "",
        line,
        flags=re.IGNORECASE,
    )
    line = _strip_year_suffix(line)
    line = re.sub(r",\s*Volume\s+\d+.*$", "", line, flags=re.IGNORECASE)
    return line.strip(" ,.;—-")
def _first_year(values: Sequence[str]) -> str:
    for value in values:
        match = re.search(r"\b((?:19|20)\d{2})\b", value)
        if match:
            return match.group(1)
    return ""
def _card_metadata(description: str) -> Dict[str, str]:
    """Derive bibliographic fields from a resource-card contributor blurb."""
    paragraphs = _description_paragraphs(description)
    all_lines = [line for paragraph in paragraphs for line in paragraph]
    metadata_lines = all_lines[1:]
    ignored_prefixes = (
        "from the book:",
        "editors:",
        "translation:",
        "isbn:",
        "material on this page",
        "published by ",
    )

    author = ""
    for line in metadata_lines:
        lower = line.lower()
        if lower.startswith("oleh "):
            author = line[5:].strip()
            break
    if not author:
        for line in metadata_lines:
            lower = line.lower()
            if lower.startswith(ignored_prefixes):
                continue
            if lower == "additional chapters available":
                continue
            if re.search(r"\b(?:\d+)\s+(?:pages|minutes)\b", lower):
                continue
            if re.search(r"\b(?:19|20)\d{2}\b", line):
                if lower.startswith("international center on nonviolent conflict"):
                    author = _publisher_name(line)
                continue
            if line.strip():
                author = line.strip()
                break

    publisher = ""
    publisher_line = ""
    for line in metadata_lines:
        lower = line.lower()
        if lower.startswith(ignored_prefixes) or lower == "additional chapters available":
            continue
        if not re.search(r"\b(?:19|20)\d{2}\b", line):
            continue
        candidate = _publisher_name(line)
        if candidate:
            publisher = candidate
            publisher_line = line
            break
    if not publisher:
        for line in metadata_lines:
            if line.lower().startswith("published by "):
                publisher = PUBLISHER
                break

    translation_lines = [
        line for line in all_lines if line.lower().startswith("translation:")
    ]
    translation = " ".join(translation_lines)
    translation_date = _date_from_line(translation)
    pages = ""
    duration_minutes = ""
    for line in all_lines:
        pages_match = re.search(r"\b(\d+)\s+pages\b", line, flags=re.IGNORECASE)
        duration_match = re.search(
            r"\b(\d+)\s+minutes\b", line, flags=re.IGNORECASE
        )
        if pages_match:
            pages = pages_match.group(1)
        if duration_match:
            duration_minutes = duration_match.group(1)

    publication_date = _date_from_line(publisher_line)
    year = _first_year([publisher_line, *metadata_lines])
    if not publication_date and year:
        publication_date = year
    return {
        "author": author,
        "publisher": publisher or PUBLISHER,
        "year": year,
        "publication_date": publication_date,
        "translation": translation,
        "translation_date": translation_date,
        "pages": pages,
        "duration_minutes": duration_minutes,
        "publication_data": "\n".join(metadata_lines),
    }
def _media_kind(classes: Sequence[str], url: str = "") -> str:
    values = {str(value).lower() for value in classes}
    path = urlparse(url).path.lower()
    if "upload" in values and (not url or path.endswith(".pdf")):
        return "pdf"
    if "film" in values:
        return "film"
    return "link"
class _ResourceCardParser(HTMLParser):
    """Parse `.search-item` cards without requiring third-party HTML libs."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: List[Dict[str, Any]] = []
        self._card: Optional[Dict[str, Any]] = None
        self._depth = 0
        self._title_depth: Optional[int] = None
        self._description_depth: Optional[int] = None
        self._title_parts: List[str] = []
        self._description_parts: List[str] = []
        self._media: Optional[Dict[str, Any]] = None

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        attributes = dict(attrs)
        classes = set((attributes.get("class") or "").split())
        if self._card is None:
            if tag == "div" and "search-item" in classes:
                self._card = {
                    "title": "",
                    "resource_url": "",
                    "description": "",
                    "media": [],
                }
                self._depth = 1
            return

        if tag == "div":
            self._depth += 1
        if tag == "h2" and self._title_depth is None:
            self._title_depth = self._depth
            self._title_parts = []
        if tag == "div" and "resource-contributor" in classes:
            self._description_depth = self._depth
            self._description_parts = []
        if tag == "p" and self._description_depth is not None and self._description_parts:
            self._description_parts.append("\n\n")
        if tag == "br" and self._description_depth is not None:
            self._description_parts.append("\n")
        if tag == "a":
            href = urljoin(BASE_URL, html.unescape(attributes.get("href") or ""))
            if self._title_depth is not None and not self._card["resource_url"]:
                self._card["resource_url"] = href
            if {"resource-link", "resource-shortcut"}.issubset(classes):
                self._media = {
                    "url": href,
                    "classes": sorted(classes),
                    "text_parts": [],
                }

    def handle_endtag(self, tag: str) -> None:
        if self._card is None:
            return
        if tag == "h2" and self._title_depth is not None:
            self._card["title"] = _clean_text("".join(self._title_parts))
            self._title_depth = None
        if tag == "a" and self._media is not None:
            media = dict(self._media)
            media["text"] = _clean_text("".join(media.pop("text_parts", [])))
            media["kind"] = _media_kind(media.get("classes", []), media["url"])
            self._card["media"].append(media)
            self._media = None
        if tag == "div" and self._description_depth == self._depth:
            self._card["description"] = _clean_multiline(
                "".join(self._description_parts)
            )
            self._description_depth = None
        if tag == "div":
            self._depth -= 1
            if self._depth == 0:
                if self._description_depth is not None:
                    self._card["description"] = _clean_multiline(
                        "".join(self._description_parts)
                    )
                self.cards.append(self._card)
                self._card = None
                self._title_depth = None
                self._description_depth = None
                self._media = None

    def handle_data(self, data: str) -> None:
        if self._card is None:
            return
        if self._title_depth is not None:
            self._title_parts.append(data)
        if self._description_depth is not None:
            self._description_parts.append(data)
        if self._media is not None:
            self._media.setdefault("text_parts", []).append(data)
def parse_resource_cards(page_html: str) -> List[Dict[str, Any]]:
    parser = _ResourceCardParser()
    parser.feed(page_html)
    return parser.cards
def _extract_fwp_json(page_html: str) -> Dict[str, Any]:
    marker = "window.FWP_JSON"
    marker_pos = page_html.find(marker)
    if marker_pos < 0:
        return {}
    object_start = page_html.find("{", marker_pos)
    if object_start < 0:
        return {}
    try:
        value, _ = JSONDecoder().raw_decode(page_html[object_start:])
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}
def parse_library_page(page_html: str) -> Tuple[List[Dict[str, Any]], int, int]:
    """Return cards, total pages, and total filtered rows from one page."""
    fwp = _extract_fwp_json(page_html)
    pager = fwp.get("preload_data", {}).get("settings", {}).get("pager", {})
    try:
        total_pages = max(1, int(pager.get("total_pages", 1)))
    except (TypeError, ValueError):
        total_pages = 1
    try:
        total_rows = max(0, int(pager.get("total_rows", 0)))
    except (TypeError, ValueError):
        total_rows = 0
    return parse_resource_cards(page_html), total_pages, total_rows
def _library_page_url(page: int) -> str:
    suffix = f"?fwp_language={quote(LANGUAGE_SLUG)}"
    if page > 1:
        suffix += f"&fwp_paged={page}"
    return f"{LIBRARY_URL}{suffix}"
def _resource_id(url: str) -> str:
    path = urlparse(url).path.rstrip("/")
    return unquote(path.rsplit("/", 1)[-1]) or slugify(url)
def _tags_for(item: Dict[str, Any]) -> List[str]:
    return [PROVENANCE_TAG, LANGUAGE_LABEL]
def _normalize_card(card: Dict[str, Any]) -> Dict[str, Any]:
    resource_url = str(card.get("resource_url") or "").strip()
    title = str(card.get("title") or _resource_id(resource_url)).strip()
    description = str(card.get("description") or "").strip()
    derived = _card_metadata(description)
    media = []
    for raw_media in card.get("media") or []:
        media_item = dict(raw_media)
        media_item["url"] = urljoin(BASE_URL, str(media_item.get("url") or ""))
        media_item["kind"] = _media_kind(media_item.get("classes", []), media_item["url"])
        media.append(media_item)
    pdf_media = [item for item in media if item.get("kind") == "pdf"]
    primary_media = media[0] if media else {}
    item_id = _resource_id(resource_url)
    return {
        "id": item_id,
        "slug": slugify(item_id or title),
        "title": title,
        "author": derived["author"],
        "description": description,
        "publisher": derived["publisher"],
        "year": derived["year"],
        "publication_date": derived["publication_date"],
        "translation": derived["translation"],
        "translation_date": derived["translation_date"],
        "pages": derived["pages"],
        "duration_minutes": derived["duration_minutes"],
        "publication_data": derived["publication_data"],
        "language": LANGUAGE_LABEL,
        "media_type": str(primary_media.get("kind") or "none"),
        "media_url": str(primary_media.get("url") or ""),
        "media": media,
        "pdf_url": str(pdf_media[0].get("url") or "") if pdf_media else "",
        "source_url": resource_url,
        "tags": _tags_for({}),
    }
def fetch_library(
    *,
    limit: Optional[int] = None,
    timeout_s: int = 30,
    retries: int = 3,
    backoff_s: float = 0.5,
    sleep_s: float = 10.0,
    insecure_ssl: bool = False,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Fetch all filtered library pages and return normalized metadata."""
    if limit is not None and limit < 1:
        raise ValueError("--limit must be >= 1")

    fetched_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    items: List[Dict[str, Any]] = []
    seen: set[str] = set()
    total_pages = 1
    total_available = 0
    pages_fetched = 0

    page = 1
    while page <= total_pages:
        page_html = http_get_text(
            _library_page_url(page),
            timeout_s=timeout_s,
            retries=retries,
            backoff_s=backoff_s,
            insecure_ssl=insecure_ssl,
        )
        cards, discovered_pages, discovered_total = parse_library_page(page_html)
        total_pages = max(total_pages, discovered_pages)
        total_available = max(total_available, discovered_total)
        pages_fetched += 1
        if not cards:
            break
        for card in cards:
            item = _normalize_card(card)
            key = item["source_url"] or item["id"]
            if key in seen:
                continue
            seen.add(key)
            items.append(item)
            if limit is not None and len(items) >= limit:
                break
        if limit is not None and len(items) >= limit:
            break
        if sleep_s > 0 and page < total_pages:
            time.sleep(sleep_s)
        page += 1

    if not total_available:
        total_available = len(items)
    meta = {
        "base_url": BASE_URL,
        "library_url": LIBRARY_URL,
        "language": LANGUAGE_LABEL,
        "language_slug": LANGUAGE_SLUG,
        "template": TEMPLATE_NAME,
        "pages_fetched": pages_fetched,
        "total_pages": total_pages,
        "total_available": total_available,
        "total": len(items),
        "pdf_count": sum(1 for item in items if item.get("pdf_url")),
        "metadata_only_count": sum(1 for item in items if not item.get("pdf_url")),
        "limit": limit,
        "fetched_at": fetched_at,
    }
    return meta, items
# ---------------------------------------------------------------------------
# Output and PDF download
def _pdf_filename(item: Dict[str, Any]) -> str:
    return f"{slugify(str(item.get('slug') or item.get('title') or 'resource'))}.pdf"
def _pdf_subject(item: Dict[str, Any]) -> str:
    return f"{SUBJECT} · {LANGUAGE_LABEL}"
def _keywords(item: Dict[str, Any]) -> str:
    return ", ".join(_tags_for(item))
def _embed_metadata(item: Dict[str, Any], path: str, *, backup: bool) -> None:
    try:
        embed_pdf_metadata(
            path,
            title=str(item.get("title") or ""),
            author=str(item.get("author") or ""),
            subject=_pdf_subject(item),
            keywords=_keywords(item),
            publisher=str(item.get("publisher") or PUBLISHER),
            publication_date=str(
                item.get("publication_date") or item.get("year") or ""
            ),
            write_xmp=True,
            backup=backup,
        )
    except Exception as exc:
        LOG.warning("[pdf-meta] failed %s: %s", os.path.basename(path), exc)
def _manifest_record(
    item: Dict[str, Any],
    *,
    status: Status,
    file_path: Optional[str] = None,
    error: str = "",
) -> BookRecord:
    return BookRecord(
        slug=str(item.get("slug") or slugify(str(item.get("title") or "resource"))),
        title=str(item.get("title") or ""),
        author=str(item.get("author") or ""),
        status=status,
        file_path=file_path,
        source_url=str(item.get("pdf_url") or item.get("source_url") or ""),
        error=error,
        extra={
            "id": item.get("id"),
            "year": item.get("year", ""),
            "publication_date": item.get("publication_date", ""),
            "translation_date": item.get("translation_date", ""),
            "pages": item.get("pages", ""),
            "duration_minutes": item.get("duration_minutes", ""),
            "publisher": item.get("publisher") or PUBLISHER,
            "subject": _pdf_subject(item),
            "language": LANGUAGE_LABEL,
            "media_type": item.get("media_type", ""),
            "tags": _tags_for(item),
        },
    )
def download_single(
    item: Dict[str, Any],
    *,
    files_dir: str,
    timeout_s: int,
    retries: int,
    backoff_s: float,
    insecure_ssl: bool,
    embed_metadata: bool,
    embed_backup: bool,
) -> BookRecord:
    pdf_url = str(item.get("pdf_url") or "")
    if not pdf_url:
        return _manifest_record(
            item,
            status=Status.FAILED,
            error=f"no PDF download available (media_type={item.get('media_type', 'none')})",
        )
    os.makedirs(files_dir, exist_ok=True)
    dest = os.path.join(files_dir, _pdf_filename(item))
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        if embed_metadata:
            _embed_metadata(item, dest, backup=embed_backup)
        return _manifest_record(item, status=Status.SKIPPED, file_path=dest)
    try:
        download_to_path(
            pdf_url,
            dest,
            timeout_s=timeout_s,
            retries=retries,
            backoff_s=backoff_s,
            insecure_ssl=insecure_ssl,
            chunk_size=1024 * 512,
        )
        if embed_metadata:
            _embed_metadata(item, dest, backup=embed_backup)
        return _manifest_record(item, status=Status.DOWNLOADED, file_path=dest)
    except Exception as exc:
        LOG.warning("[pdf] failed %s: %s", item.get("title"), exc)
        return _manifest_record(item, status=Status.FAILED, error=str(exc))
def download_pdfs(
    items: Sequence[Dict[str, Any]],
    *,
    files_dir: str,
    timeout_s: int,
    retries: int,
    backoff_s: float,
    insecure_ssl: bool,
    embed_metadata: bool,
    embed_backup: bool,
    concurrency: int,
    sleep_s: float,
) -> List[BookRecord]:
    pdf_items = [item for item in items if item.get("pdf_url")]
    LOG.info("[pdf] processing %d PDF(s) with concurrency=%d", len(pdf_items), concurrency)

    def worker(item: Dict[str, Any]) -> BookRecord:
        return download_single(
            item,
            files_dir=files_dir,
            timeout_s=timeout_s,
            retries=retries,
            backoff_s=backoff_s,
            insecure_ssl=insecure_ssl,
            embed_metadata=embed_metadata,
            embed_backup=embed_backup,
        )

    if concurrency <= 1:
        records: List[BookRecord] = []
        for index, item in enumerate(
            iter_with_progress(pdf_items, desc="pdfs", log_every=10), start=1
        ):
            records.append(worker(item))
            if sleep_s > 0 and index < len(pdf_items):
                time.sleep(sleep_s)
        return records
    return run_parallel(pdf_items, worker, concurrency=concurrency)
def write_calibre_import(*, out_dir: str, items: Sequence[Dict[str, Any]]) -> None:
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
        "identifier:nonviolent-conflict.org",
    ]
    rows = []
    for item in items:
        rows.append(
            {
                "title": item.get("title", ""),
                "authors": item.get("author", ""),
                "tags": ",".join(_tags_for(item)),
                "publisher": item.get("publisher") or PUBLISHER,
                "published": item.get("year", ""),
                "languages": "id",
                "rating": "",
                "cover_url": "",
                "comments": item.get("description", ""),
                "identifier:nonviolent-conflict.org": item.get("source_url", ""),
            }
        )
    write_csv(os.path.join(out_dir, "calibre_import.csv"), rows, fieldnames=fields)

def write_outputs(
    *, out_dir: str, meta: Dict[str, Any], items: Sequence[Dict[str, Any]]
) -> None:
    os.makedirs(out_dir, exist_ok=True)
    rows = [dict(item) for item in items]
    write_json(os.path.join(out_dir, "books.json"), {"meta": meta, "books": rows})
    preferred = [
        "id",
        "slug",
        "title",
        "author",
        "description",
        "publisher",
        "year",
        "publication_date",
        "translation",
        "translation_date",
        "pages",
        "duration_minutes",
        "publication_data",
        "language",
        "media_type",
        "media_url",
        "pdf_url",
        "source_url",
        "tags",
    ]
    fieldnames = stable_field_order(rows, preferred=preferred)
    csv_rows = []
    for row in rows:
        csv_row = dict(row)
        csv_row["tags"] = "|".join(_tags_for(row))
        csv_rows.append(csv_row)
    write_csv(os.path.join(out_dir, "books.csv"), csv_rows, fieldnames=fieldnames)
    write_calibre_import(out_dir=out_dir, items=rows)
def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    parser = argparse.ArgumentParser(
        description="Scrape the Indonesian ICNC Resource Library collection"
    )
    add_out_dir_args(parser, default=DEFAULT_OUT_DIR)
    add_http_args(parser)
    parser.set_defaults(sleep_s=10.0)
    parser.add_argument(
        "--files-dir", default=DEFAULT_FILES_DIR, help="Where to write downloaded PDFs"
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="Limit total records written/downloaded"
    )
    parser.add_argument(
        "--download-pdfs",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Download available PDF resources (default: enabled)",
    )
    parser.add_argument(
        "--no-embed-pdf-metadata",
        action="store_true",
        help="Do not embed title/author/subject/keywords metadata in PDFs",
    )
    parser.add_argument(
        "--embed-backup", action="store_true", help="Create .bak files before embedding"
    )
    args = parser.parse_args()

    meta, items = fetch_library(
        limit=args.limit,
        timeout_s=args.timeout_s,
        retries=args.retries,
        backoff_s=args.backoff_s,
        sleep_s=args.sleep_s,
        insecure_ssl=args.insecure_ssl,
    )
    write_outputs(out_dir=args.out_dir, meta=meta, items=items)
    LOG.info("Fetched %d resource records (%d PDFs).", len(items), meta["pdf_count"])

    if not args.download_pdfs:
        LOG.info("PDF download disabled.")
        return

    records = download_pdfs(
        items,
        files_dir=args.files_dir,
        timeout_s=args.timeout_s,
        retries=args.retries,
        backoff_s=args.backoff_s,
        insecure_ssl=args.insecure_ssl,
        embed_metadata=not args.no_embed_pdf_metadata,
        embed_backup=args.embed_backup,
        concurrency=args.concurrency,
        sleep_s=args.sleep_s,
    )
    write_manifest(
        records,
        out_dir=args.out_dir,
        json_name="books_manifest.json",
        csv_name="books_manifest.csv",
        preferred_fields=[
            "slug",
            "id",
            "title",
            "author",
            "year",
            "publisher",
            "subject",
            "language",
            "media_type",
            "tags",
            "status",
            "file_path",
            "source_url",
            "error",
        ],
    )
    LOG.info("Wrote PDF manifest for %d record(s).", len(records))
if __name__ == "__main__":
    main()
