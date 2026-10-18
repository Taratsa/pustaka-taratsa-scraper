#!/usr/bin/env python3
"""Scrape Bahasa Indonesia texts from the Southeast Asian Anarchist Library.

Source: https://sea.theanarchistlibrary.org/category/language/bahasa-indonesia

The category page is paginated (20 entries per page by default, up to 500
via the ``rows`` query param). Each entry links to a ``/library/<slug>``
detail page that exposes:

- title          (``<h1 id="text-title">``)
- author         (``<h3 id="text-author">``)
- PDF download   (``/library/<slug>.pdf`` and ``/library/<slug>.a4.pdf``)
- EPUB download  (``/library/<slug>.epub``)

We fetch the listing (all pages), optionally visit each detail page for
author/title, then download PDF/EPUB and embed metadata.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import time
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urljoin

from pustaka.cli import add_http_args, add_out_dir_args
from pustaka.config import get_layout
from pustaka.http import download_to_path, http_get_text
from pustaka.io import stable_field_order, write_csv, write_json
from pustaka.manifest import BookRecord, Status, write_manifest
from pustaka.parallel import run_parallel
from pustaka.epub import embed_epub_metadata
from pustaka.pdf import embed_pdf_metadata
from pustaka.progress import iter_with_progress

LOG = logging.getLogger(__name__)

BASE_URL = "https://sea.theanarchistlibrary.org"
CATEGORY_URL = f"{BASE_URL}/category/language/bahasa-indonesia"
# The /id sub-filter is the Bahasa Indonesia language tag (497 of 502 texts).
CATEGORY_ID_URL = f"{BASE_URL}/category/language/bahasa-indonesia/id"
PUBLISHER = "Southeast Asian Anarchist Library"
PROVENANCE_TAG = f"{BASE_URL}/"

_LAYOUT = get_layout("sea_anarchist_library")
DEFAULT_OUT_DIR = _LAYOUT.out_dir
DEFAULT_FILES_DIR = _LAYOUT.files_dir

# A listing entry anchor. AMuseWiki renders two listing layouts: a compact
# one whose main <a> carries class="list-group-item", and a cover-image one
# where that class sits on the wrapping <div> and the anchors inside are bare.
# So match by URL shape, not by class.
_LIBRARY_HREF_RE = re.compile(
    r"^https://sea\.theanarchistlibrary\.org/library/([a-z0-9-]+)$"
)
_PAGINATION_NEXT_RE = re.compile(r'<link\s+rel="next"\s+href="([^"]+)"')
_PAGE_LINK_RE = re.compile(r'href="([^"]*page=\d+[^"]*)"')
_AUTHOR_RE = re.compile(r'<h3[^>]*id="text-author"[^>]*>(.*?)</h3>', re.DOTALL)
_TITLE_RE = re.compile(
    r'<h1[^>]*id="text-title"[^>]*>(.*?)</h1>', re.DOTALL
)

# Preamble metadata blocks (detail pages). Each is a plain <div id="..."> with
# a label span plus either free text or <a class="text-*-item"> category links.
_PREAMBLE_BLOCK_RES: Dict[str, re.Pattern[str]] = {
    "title": re.compile(r'<div id="texttitle">(.*?)</div>', re.DOTALL),
    "authors": re.compile(r'<div id="authors">(.*?)</div>', re.DOTALL),
    "topics": re.compile(r'<div id="topics">(.*?)</div>', re.DOTALL),
    "language": re.compile(r'<div id="languages">(.*?)</div>', re.DOTALL),
    "publication": re.compile(r'<div id="publications">(.*?)</div>', re.DOTALL),
    "notes": re.compile(r'<div id="preamblenotes">(.*?)</div>', re.DOTALL),
}
_LABEL_SPAN_RE = re.compile(r'<span[^>]*id="[^"]*-label"[^>]*>.*?</span>', re.DOTALL)
_ANCHOR_TEXT_RE = re.compile(r"<a[^>]*>(.*?)</a>", re.DOTALL)
# Fields built from category <a class="text-*-item"> links: join anchors.
# Everything else (title, notes) is free prose → strip tags as a whole.
_LINK_LIST_FIELDS = frozenset({"authors", "topics", "publication", "language"})


class _ListingParser(HTMLParser):
    """Extract library entry URLs and pubdates from a category listing page.

    Tracks ``.amw-listing-item`` divs and takes the first matching
    ``/library/<slug>`` anchor inside each, instead of relying on the
    anchor's class — that class moves between the two listing layouts
    (compact vs cover-image), which previously dropped every entry that
    had a cover thumbnail.

    The pubdate lives in an element carrying
    ``amw-list-text-pubdate-locale``: a ``<small>`` directly (cover
    layout) or a ``<span>`` wrapping one (compact layout).
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.entries: List[str] = []
        self.pubdates: List[str] = []  # parallel to entries
        self._depth: int = 0  # <div> nesting depth inside the current item
        self._captured: bool = False
        self._current_index: int = -1
        self._date_pending: bool = False  # saw the wrapper, waiting for <small>
        self._date_capture: bool = False
        self._date_buf: List[str] = []

    def handle_starttag(
        self, tag: str, attrs: List[Tuple[str, Optional[str]]]
    ) -> None:
        values = {k.lower(): v for k, v in attrs if v}
        tag = tag.lower()
        if tag == "div":
            if self._depth:
                self._depth += 1
            elif "amw-listing-item" in (values.get("class") or ""):
                self._depth = 1
                self._captured = False
            return
        if not self._depth:
            return
        classes = values.get("class") or ""
        if tag in ("small", "span") and "amw-list-text-pubdate-locale" in classes:
            if tag == "small":
                self._date_capture = True
                self._date_buf = []
            else:
                self._date_pending = True
            return
        if tag == "small" and self._date_pending:
            self._date_capture = True
            self._date_buf = []
            self._date_pending = False
            return
        if tag != "a" or self._captured:
            return
        href = values.get("href") or ""
        if _LIBRARY_HREF_RE.match(href):
            self.entries.append(href)
            self.pubdates.append("")
            self._current_index = len(self.entries) - 1
            self._captured = True

    def handle_data(self, data: str) -> None:
        if self._date_capture:
            self._date_buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "small" and self._date_capture:
            self._date_capture = False
            date_text = "".join(self._date_buf).strip()
            if date_text and 0 <= self._current_index < len(self.entries):
                self.pubdates[self._current_index] = date_text
        elif tag == "span":
            self._date_pending = False
        elif tag == "div" and self._depth:
            self._depth -= 1


def _strip_tags(text: str) -> str:
    """Remove HTML tags and collapse whitespace.

    Inline tags (<a>, <strong>) are removed without leaving a space behind
    so "dari “<a>X</a>”" stays "dari “X”" rather than "dari “ X ”".
    Block-level tags keep a separating space.
    """
    text = re.sub(r"</?(?:a|em|strong|i|b|span|small)\b[^>]*>", "", text)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _fetch_listing_page(
    url: str,
    *,
    timeout_s: int,
    retries: int,
    backoff_s: float,
    insecure_ssl: bool,
) -> str:
    return http_get_text(
        url,
        timeout_s=timeout_s,
        retries=retries,
        backoff_s=backoff_s,
        insecure_ssl=insecure_ssl,
    )


_MONTHS = {
    "Jan": "01", "Feb": "02", "Mar": "03", "Apr": "04", "May": "05",
    "Jun": "06", "Jul": "07", "Aug": "08", "Sep": "09", "Oct": "10",
    "Nov": "11", "Dec": "12",
}


def _iso_pubdate(raw: str) -> str:
    """Parse an AMuseWiki listing date like "Oct 24, 2022" into "2022-10-24".

    Returns "" when the shape isn't recognized, so a site-side format
    change degrades to an empty date instead of a crash.
    """
    m = re.match(r"([A-Z][a-z]{2})\s+(\d{1,2}),\s*(\d{4})$", raw.strip())
    if not m:
        return ""
    month = _MONTHS.get(m.group(1), "")
    if not month:
        return ""
    return f"{m.group(3)}-{month}-{int(m.group(2)):02d}"


def _extract_entries(html_text: str) -> List[Tuple[str, str]]:
    """Return ``(url, iso_pubdate)`` pairs, deduplicated in order."""
    parser = _ListingParser()
    parser.feed(html_text)
    seen: Dict[str, None] = {}
    out: List[Tuple[str, str]] = []
    for url, pubdate in zip(parser.entries, parser.pubdates):
        if url in seen:
            continue
        seen[url] = None
        out.append((url, _iso_pubdate(pubdate)))
    return out


def _extract_next_page(html_text: str, base_url: str) -> Optional[str]:
    m = _PAGINATION_NEXT_RE.search(html_text)
    if m:
        return urljoin(base_url, m.group(1))
    return None


def _slug_from_url(url: str) -> str:
    """Extract the slug from a /library/<slug> URL."""
    parsed = url.rstrip("/").split("/")[-1]
    return parsed


def fetch_listing(
    *,
    category_url: str,
    page_size: int,
    limit: Optional[int],
    timeout_s: int,
    retries: int,
    backoff_s: float,
    sleep_s: float,
    insecure_ssl: bool,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Walk the category listing pages and collect entry URLs."""
    items: List[Dict[str, Any]] = []
    seen_slugs: Dict[str, None] = {}
    page_url: Optional[str] = category_url
    pages_fetched = 0

    while page_url:
        LOG.info("fetching listing page %d: %s", pages_fetched + 1, page_url)
        html_text = _fetch_listing_page(
            page_url,
            timeout_s=timeout_s,
            retries=retries,
            backoff_s=backoff_s,
            insecure_ssl=insecure_ssl,
        )
        pages_fetched += 1

        for url, pubdate in _extract_entries(html_text):
            slug = _slug_from_url(url)
            if slug in seen_slugs:
                continue
            seen_slugs[slug] = None
            items.append(
                {
                    "slug": slug,
                    "source_url": url,
                    "detail_url": url,
                    "pdf_url": f"{url}.pdf",
                    "epub_url": f"{url}.epub",
                    "a4_pdf_url": f"{url}.a4.pdf",
                    "year": pubdate,
                }
            )
            if limit is not None and len(items) >= limit:
                break

        if limit is not None and len(items) >= limit:
            break

        page_url = _extract_next_page(html_text, page_url)
        if page_url and sleep_s > 0:
            time.sleep(sleep_s)

    meta = {
        "base_url": BASE_URL,
        "category_url": category_url,
        "publisher": PUBLISHER,
        "item_count": len(items),
        "pages_fetched": pages_fetched,
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    return meta, items


def _extract_preamble(html_text: str) -> Dict[str, str]:
    """Pull the detail page's preamble metadata fields as plain text.

    Multi-value fields (authors, topics, publications) join their anchor
    texts with ", "; single-value fields (title, language) return the first.
    ``notes`` may contain inline HTML, so tags are stripped as usual.
    """
    out: Dict[str, str] = {}
    for key, pattern in _PREAMBLE_BLOCK_RES.items():
        m = pattern.search(html_text)
        if not m:
            out[key] = ""
            continue
        block = _LABEL_SPAN_RE.sub("", m.group(1))
        if key in _LINK_LIST_FIELDS:
            anchor_texts = [
                _strip_tags(t) for t in _ANCHOR_TEXT_RE.findall(block)
                if _strip_tags(t)
            ]
            out[key] = ", ".join(anchor_texts)
        else:
            out[key] = _strip_tags(block)
    return out


def fetch_detail(
    item: Dict[str, Any],
    *,
    timeout_s: int,
    retries: int,
    backoff_s: float,
    insecure_ssl: bool,
) -> Dict[str, Any]:
    """Visit a detail page and enrich the item with title/author/publication."""
    url = str(item["detail_url"])
    try:
        html_text = http_get_text(
            url,
            timeout_s=timeout_s,
            retries=retries,
            backoff_s=backoff_s,
            insecure_ssl=insecure_ssl,
        )
    except Exception as exc:
        LOG.warning("[detail] failed %s: %s", item["slug"], exc)
        return item

    m = _TITLE_RE.search(html_text)
    if m:
        item["title"] = _strip_tags(m.group(1))
    m = _AUTHOR_RE.search(html_text)
    if m:
        item["author"] = _strip_tags(m.group(1))

    preamble = _extract_preamble(html_text)
    # The preamble is authoritative for title/author when present (it carries
    # the "anonymous" author link, which the h3 header may render differently).
    if preamble.get("title"):
        item["title"] = preamble["title"]
    if preamble.get("authors"):
        item["author"] = preamble["authors"]
    # Publication = the book's own publisher (e.g. "East Priangan Student Union").
    item["publication"] = preamble.get("publication", "")
    item["topics"] = preamble.get("topics", "")
    item["language"] = preamble.get("language", "")
    item["notes"] = preamble.get("notes", "")
    item["publisher"] = item["publication"] or PUBLISHER
    return item


def fetch_details(
    items: List[Dict[str, Any]],
    *,
    timeout_s: int,
    retries: int,
    backoff_s: float,
    insecure_ssl: bool,
) -> List[Dict[str, Any]]:
    if not items:
        return items
    results: List[Dict[str, Any]] = []
    for index, item in enumerate(
        iter_with_progress(items, desc="details", log_every=25), start=1
    ):
        results.append(
            fetch_detail(
                item,
                timeout_s=timeout_s,
                retries=retries,
                backoff_s=backoff_s,
                insecure_ssl=insecure_ssl,
            )
        )
    return results


def _download_one(
    item: Dict[str, Any],
    *,
    files_dir: str,
    timeout_s: int,
    retries: int,
    backoff_s: float,
    insecure_ssl: bool,
    prefer_format: str,
    embed_metadata: bool,
    embed_backup: bool,
) -> BookRecord:
    slug = str(item["slug"])
    os.makedirs(files_dir, exist_ok=True)

    # Pick the preferred URL and extension.
    if prefer_format == "epub":
        url = str(item.get("epub_url") or "")
        ext = "epub"
    else:
        url = str(item.get("pdf_url") or "")
        ext = "pdf"
    # Fallback if the preferred one is missing.
    if not url:
        url = str(item.get("pdf_url") or item.get("epub_url") or "")
        ext = "pdf" if ".pdf" in url else "epub"

    dest = os.path.join(files_dir, f"{slug}.{ext}")
    if os.path.isfile(dest) and os.path.getsize(dest) > 0:
        if embed_metadata and ext == "pdf":
            try:
                embed_pdf_metadata(
                    dest,
                    title=str(item.get("title") or ""),
                    author=str(item.get("author") or ""),
                    subject="Bahasa Indonesia",
                    description=str(item.get("notes") or ""),
                    keywords=PROVENANCE_TAG,
                    publisher=str(item.get("publisher") or PUBLISHER),
                    publication_date=str(item.get("year") or ""),
                    write_xmp=True,
                    backup=embed_backup,
                )
            except Exception as exc:
                LOG.warning("[metadata] failed %s: %s", slug, exc)
        return _manifest_record(item, status=Status.SKIPPED, file_path=dest)

    if not url:
        return _manifest_record(item, status=Status.FAILED, error="no downloadable file")

    try:
        download_to_path(
            url,
            dest,
            timeout_s=timeout_s,
            retries=retries,
            backoff_s=backoff_s,
            insecure_ssl=insecure_ssl,
        )
        if ext == "pdf":
            with open(dest, "rb") as f:
                if f.read(5) != b"%PDF-":
                    raise RuntimeError("downloaded response is not a PDF")
        elif ext == "epub":
            import zipfile

            if not zipfile.is_zipfile(dest):
                raise RuntimeError("downloaded response is not a valid EPUB (zip)")
        if embed_metadata:
            if ext == "pdf":
                embed_pdf_metadata(
                    dest,
                    title=str(item.get("title") or ""),
                    author=str(item.get("author") or ""),
                    subject="Bahasa Indonesia",
                    description=str(item.get("notes") or ""),
                    keywords=PROVENANCE_TAG,
                    publisher=str(item.get("publisher") or PUBLISHER),
                    publication_date=str(item.get("year") or ""),
                    write_xmp=True,
                    backup=embed_backup,
                )
            else:
                embed_epub_metadata(
                    dest,
                    title=str(item.get("title") or ""),
                    author=str(item.get("author") or ""),
                    subject="Bahasa Indonesia",
                    description=str(item.get("notes") or ""),
                    keywords=PROVENANCE_TAG,
                    publisher=str(item.get("publisher") or PUBLISHER),
                    publication_date=str(item.get("year") or ""),
                    write_xmp=False,
                    backup=embed_backup,
                )
    except Exception as exc:
        LOG.warning("[download] failed %s: %s", slug, exc)
        return _manifest_record(item, status=Status.FAILED, error=str(exc))

    return _manifest_record(item, status=Status.DOWNLOADED, file_path=dest)


def _manifest_record(
    item: Dict[str, Any],
    *,
    status: Status,
    file_path: Optional[str] = None,
    error: str = "",
) -> BookRecord:
    return BookRecord(
        slug=str(item["slug"]),
        title=str(item.get("title") or ""),
        author=str(item.get("author") or ""),
        status=status,
        file_path=file_path,
        source_url=str(item.get("source_url") or ""),
        error=error,
        extra={
            "pdf_url": item.get("pdf_url", ""),
            "epub_url": item.get("epub_url", ""),
            "a4_pdf_url": item.get("a4_pdf_url", ""),
            # Per-book Publication field when --fetch-details ran; falls back
            # to the library-wide constant (see fetch_detail).
            "publisher": str(item.get("publisher") or PUBLISHER),
            "publication": item.get("publication", ""),
            "topics": item.get("topics", ""),
            "language": item.get("language", ""),
            "notes": item.get("notes", ""),
            "year": item.get("year", ""),
        },
    )


def download_files(
    items: List[Dict[str, Any]],
    *,
    files_dir: str,
    timeout_s: int,
    retries: int,
    backoff_s: float,
    insecure_ssl: bool,
    concurrency: int,
    prefer_format: str,
    embed_metadata: bool,
    embed_backup: bool,
) -> List[BookRecord]:
    def worker(item: Dict[str, Any]) -> BookRecord:
        return _download_one(
            item,
            files_dir=files_dir,
            timeout_s=timeout_s,
            retries=retries,
            backoff_s=backoff_s,
            insecure_ssl=insecure_ssl,
            prefer_format=prefer_format,
            embed_metadata=embed_metadata,
            embed_backup=embed_backup,
        )

    if concurrency <= 1:
        records: List[BookRecord] = []
        for index, item in enumerate(
            iter_with_progress(items, desc="files", log_every=20), start=1
        ):
            records.append(worker(item))
            if backoff_s > 0 and index < len(items):
                time.sleep(backoff_s)
        return records
    return run_parallel(items, worker, concurrency=concurrency)


def write_outputs(
    *, out_dir: str, meta: Dict[str, Any], items: Sequence[Dict[str, Any]]
) -> None:
    os.makedirs(out_dir, exist_ok=True)
    rows = [dict(item) for item in items]
    write_json(os.path.join(out_dir, "books.json"), {"meta": meta, "books": rows})
    csv_rows = []
    for item in rows:
        row = dict(item)
        csv_rows.append(row)
    fields = stable_field_order(
        csv_rows,
        preferred=[
            "slug",
            "title",
            "author",
            "publication",
            "publisher",
            "language",
            "topics",
            "notes",
            "year",
            "source_url",
            "detail_url",
            "pdf_url",
            "epub_url",
            "a4_pdf_url",
        ],
    )
    write_csv(os.path.join(out_dir, "books.csv"), csv_rows, fieldnames=fields)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scrape Bahasa Indonesia texts from the SEA Anarchist Library"
    )
    add_out_dir_args(parser, default=DEFAULT_OUT_DIR)
    parser.add_argument(
        "--files-dir",
        default=DEFAULT_FILES_DIR,
        help=f"Directory for downloaded files (default: {DEFAULT_FILES_DIR})",
    )
    add_http_args(parser)
    parser.add_argument(
        "--page-size",
        type=int,
        default=200,
        help="Entries per listing page (20-500, default: 200)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Stop after collecting this many entries",
    )
    parser.add_argument(
        "--fetch-details",
        action="store_true",
        help="Visit each detail page to get title/author (slower)",
    )
    parser.add_argument(
        "--prefer-format",
        choices=["epub", "pdf"],
        default="epub",
        help="Preferred download format (default: epub)",
    )
    parser.add_argument(
        "--embed-metadata",
        action="store_true",
        help="Embed title/author/subject into downloaded PDFs",
    )
    parser.add_argument(
        "--embed-backup",
        action="store_true",
        help="Write a .bak alongside each PDF before embedding",
    )
    return parser


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    args = build_parser().parse_args()

    meta, items = fetch_listing(
        category_url=CATEGORY_ID_URL,
        page_size=args.page_size,
        limit=args.limit,
        timeout_s=args.timeout_s,
        retries=args.retries,
        backoff_s=args.backoff_s,
        sleep_s=args.sleep_s,
        insecure_ssl=args.insecure_ssl,
    )
    write_outputs(out_dir=args.out_dir, meta=meta, items=items)
    LOG.info(
        "collected %d entries from %d listing pages",
        len(items),
        meta["pages_fetched"],
    )

    if args.fetch_details:
        items = fetch_details(
            items,
            timeout_s=args.timeout_s,
            retries=args.retries,
            backoff_s=args.backoff_s,
            insecure_ssl=args.insecure_ssl,
        )
        write_outputs(out_dir=args.out_dir, meta=meta, items=items)
        LOG.info("enriched %d entries with detail pages", len(items))

    records = download_files(
        items,
        files_dir=args.files_dir,
        timeout_s=args.timeout_s,
        retries=args.retries,
        backoff_s=args.backoff_s,
        insecure_ssl=args.insecure_ssl,
        concurrency=args.concurrency,
        prefer_format=args.prefer_format,
        embed_metadata=args.embed_metadata,
        embed_backup=args.embed_backup,
    )
    write_manifest(
        records,
        out_dir=args.out_dir,
    )
    LOG.info(
        "done: %d downloaded, %d skipped, %d failed",
        sum(1 for r in records if r.status == Status.DOWNLOADED),
        sum(1 for r in records if r.status == Status.SKIPPED),
        sum(1 for r in records if r.status == Status.FAILED),
    )


if __name__ == "__main__":
    main()
