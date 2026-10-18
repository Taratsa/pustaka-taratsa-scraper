#!/usr/bin/env python3
"""Scrape the Pustaka Agraria Blogger collection and download its files."""

from __future__ import annotations

import argparse
import html
import logging
import os
import re
import time
import urllib.request
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs, urlparse

from pustaka.cli import add_http_args, add_out_dir_args
from pustaka.config import get_layout
from pustaka.http import download_to_path, http_get_json
from pustaka.io import slugify, stable_field_order, write_csv, write_json
from pustaka.manifest import BookRecord, Status, write_manifest
from pustaka.parallel import run_parallel
from pustaka.pdf import embed_pdf_metadata
from pustaka.progress import iter_with_progress

LOG = logging.getLogger(__name__)

BASE_URL = "https://www.pustakaagraria.or.id"
FEED_URL = f"{BASE_URL}/feeds/posts/default"
PUBLISHER = "Pustaka Agraria"
PROVENANCE_TAG = f"{BASE_URL}/"
DEFAULT_PAGE_SIZE = 100

_LAYOUT = get_layout("pustaka_agraria")
DEFAULT_OUT_DIR = _LAYOUT.out_dir
DEFAULT_FILES_DIR = _LAYOUT.files_dir


class _ContentParser(HTMLParser):
    """Extract links, images, and readable text from a Blogger post body."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: List[str] = []
        self.images: List[str] = []
        self.text: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        values = {key.lower(): value for key, value in attrs if value}
        if tag.lower() in ("a", "iframe") and values.get("href" if tag.lower() == "a" else "src"):
            self.links.append(str(values["href" if tag.lower() == "a" else "src"]))
        if tag.lower() == "img" and values.get("src"):
            self.images.append(str(values["src"]))

    def handle_data(self, data: str) -> None:
        value = " ".join(data.split())
        if value:
            self.text.append(value)


def _value(obj: Any) -> str:
    if isinstance(obj, dict):
        return str(obj.get("$t") or "").strip()
    return str(obj or "").strip()


def _post_id(entry: Dict[str, Any]) -> str:
    value = _value(entry.get("id"))
    match = re.search(r"\.post-(\d+)$", value)
    return match.group(1) if match else value


def _alternate_url(entry: Dict[str, Any]) -> str:
    for link in entry.get("link") or []:
        if isinstance(link, dict) and link.get("rel") == "alternate":
            return str(link.get("href") or "")
    return ""


def _extract_drive_id(url: str) -> Optional[str]:
    decoded = html.unescape(url)
    patterns = (
        r"drive\.google\.com/file/d/([A-Za-z0-9_-]+)",
        r"drive\.google\.com/(?:open|uc)\?[^#]*\bid=([A-Za-z0-9_-]+)",
        r"docs\.google\.com/[^/]+/d/([A-Za-z0-9_-]+)",
    )
    for pattern in patterns:
        match = re.search(pattern, decoded, flags=re.IGNORECASE)
        if match:
            return match.group(1)
    query_id = parse_qs(urlparse(decoded).query).get("id")
    return query_id[0] if query_id else None


def _parse_content(content: str) -> Dict[str, Any]:
    raw_content = html.unescape(content or "")
    parser = _ContentParser()
    parser.feed(raw_content)

    download_url = ""
    drive_id = ""
    for link in parser.links:
        found_id = _extract_drive_id(link)
        if found_id:
            download_url = link
            drive_id = found_id
            break
        if re.search(r"\.pdf(?:[?#]|$)", link, flags=re.IGNORECASE):
            download_url = link
            break

    def field(label: str) -> str:
        for index, value in enumerate(parser.text[:-1]):
            if value.casefold() == label.casefold():
                candidate = parser.text[index + 1].strip()
                if candidate and candidate.casefold() != label.casefold():
                    return candidate
        return ""

    description = " ".join(parser.text)
    # Blogger frequently puts the cover in a plain <a href> rather than an
    # <img src>; retain that image as the cover when no img tag was present.
    cover_url = parser.images[0] if parser.images else ""
    if not cover_url:
        for link in parser.links:
            if re.search(r"\.(?:jpe?g|png|gif|webp)(?:[?#]|$)", link, flags=re.IGNORECASE):
                cover_url = link
                break
    return {
        "description": description[:1000],
        "cover_url": cover_url,
        "download_url": download_url,
        "drive_id": drive_id,
        "bibliographic_author": field("Pengarang") or field("Penulis"),
        "editor": field("Editor"),
        "publication_year": field("Tahun terbit") or field("Tahun terbitnya"),
    }


def _normalize_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
    post_id = _post_id(entry)
    parsed = _parse_content(_value(entry.get("content")))
    labels = [
        str(item.get("term") or "").strip()
        for item in entry.get("category") or []
        if isinstance(item, dict) and str(item.get("term") or "").strip()
    ]
    authors = [
        _value(item.get("name"))
        for item in entry.get("author") or []
        if isinstance(item, dict) and _value(item.get("name")) not in ("", "Unknown")
    ]
    bibliographic_author = str(parsed.get("bibliographic_author") or "").strip()
    editor = str(parsed.get("editor") or "").strip()
    author = ", ".join(authors) or bibliographic_author
    if editor and editor.casefold() != author.casefold():
        author = f"{author}; editor: {editor}" if author else f"Editor: {editor}"
    published = _value(entry.get("published"))
    publication_year = str(parsed.get("publication_year") or "").strip()
    year_match = re.search(r"\\b(\\d{4})\\b", publication_year)
    year = year_match.group(1) if year_match else (published[:4] if published else "")
    title = _value(entry.get("title"))
    return {
        "id": post_id,
        "slug": slugify(title),
        "title": title,
        "author": author,
        "editor": editor,
        "published": published,
        "year": year,
        "publication_year": publication_year,
        "updated": _value(entry.get("updated")),
        "labels": labels,
        "description": parsed["description"],
        "cover_url": parsed["cover_url"],
        "source_url": _alternate_url(entry),
        "download_url": parsed["download_url"],
        "drive_id": parsed["drive_id"],
    }


def _feed_url(start_index: int, page_size: int) -> str:
    return f"{FEED_URL}?alt=json&start-index={start_index}&max-results={page_size}"


def fetch_posts(
    *,
    page_size: int,
    limit: Optional[int],
    timeout_s: int,
    retries: int,
    backoff_s: float,
    sleep_s: float,
    insecure_ssl: bool,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    if page_size < 1:
        raise ValueError("--page-size must be >= 1")
    if limit is not None and limit < 1:
        raise ValueError("--limit must be >= 1")

    posts: List[Dict[str, Any]] = []
    total_available = 0
    start_index = 1
    pages_fetched = 0

    while True:
        payload = http_get_json(
            _feed_url(start_index, page_size),
            timeout_s=timeout_s,
            retries=retries,
            backoff_s=backoff_s,
            insecure_ssl=insecure_ssl,
        )
        feed = payload.get("feed") or {}
        entries = [entry for entry in feed.get("entry") or [] if isinstance(entry, dict)]
        total_available = int(_value(feed.get("openSearch$totalResults")) or 0)
        pages_fetched += 1

        for entry in entries:
            posts.append(_normalize_entry(entry))
            if limit is not None and len(posts) >= limit:
                break

        has_next = any(
            isinstance(link, dict) and link.get("rel") == "next"
            for link in feed.get("link") or []
        )
        if not entries or not has_next or (limit is not None and len(posts) >= limit):
            break
        start_index += len(entries)
        if sleep_s > 0:
            time.sleep(sleep_s)

    meta = {
        "base_url": BASE_URL,
        "feed_url": FEED_URL,
        "publisher": PUBLISHER,
        "total_available": total_available,
        "item_count": len(posts),
        "pages_fetched": pages_fetched,
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    return meta, posts


def _tags(item: Dict[str, Any]) -> List[str]:
    tags = [str(value) for value in item.get("labels") or [] if value]
    if PROVENANCE_TAG not in tags:
        tags.append(PROVENANCE_TAG)
    return tags


def _download_filename(item: Dict[str, Any]) -> str:
    return f"{item.get('id')}-{item.get('slug')}.pdf"


def _direct_download_url(item: Dict[str, Any]) -> str:
    drive_id = str(item.get("drive_id") or "")
    if drive_id:
        return f"https://drive.google.com/uc?export=download&id={drive_id}"
    return str(item.get("download_url") or "")



class _AccessDeniedError(RuntimeError):
    """Google Drive file is not publicly accessible (sign-in / permission page)."""


def _download_drive_file(file_id: str, *, timeout_s: int) -> bytes:
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    headers = {"User-Agent": "Mozilla/5.0"}
    base = f"https://drive.google.com/uc?export=download&id={file_id}"
    request = urllib.request.Request(base, headers=headers, method="GET")
    with opener.open(request, timeout=timeout_s) as response:
        content_type = (response.headers.get("Content-Type") or "").lower()
        body = response.read()
        final_url = response.geturl()

    if "text/html" in content_type:
        token_match = re.search(r"confirm=([0-9A-Za-z_-]+)", body.decode("utf-8", errors="replace"))
        if token_match:
            query = f"export=download&confirm={token_match.group(1)}&id={file_id}"
            request = urllib.request.Request(
                f"https://drive.google.com/uc?{query}", headers=headers, method="GET"
            )
            with opener.open(request, timeout=timeout_s) as response:
                body = response.read()
                final_url = response.geturl()

    if "accounts.google.com" in final_url or b"accounts.google.com" in body:
        raise _AccessDeniedError("Google Drive access denied (file is not public)")
    if not body.startswith(b"%PDF-"):
        raise RuntimeError("Google Drive response is not a PDF")
    return body


def _manifest_record(
    item: Dict[str, Any],
    *,
    status: Status,
    file_path: Optional[str] = None,
    error: str = "",
) -> BookRecord:
    return BookRecord(
        slug=str(item.get("slug") or "book"),
        title=str(item.get("title") or ""),
        author=str(item.get("author") or ""),
        status=status,
        file_path=file_path,
        source_url=str(item.get("source_url") or ""),
        error=error,
        extra={
            "id": item.get("id"),
            "year": item.get("year", ""),
            "published": item.get("published", ""),
            "publication_year": item.get("publication_year", ""),
            "editor": item.get("editor", ""),
            "publisher": PUBLISHER,
            "labels": item.get("labels", []),
            "tags": _tags(item),
            "download_url": item.get("download_url", ""),
            "drive_id": item.get("drive_id", ""),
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
    source = _direct_download_url(item)
    if not source:
        return _manifest_record(item, status=Status.FAILED, error="no downloadable file")

    os.makedirs(files_dir, exist_ok=True)
    dest = os.path.join(files_dir, _download_filename(item))
    if os.path.isfile(dest) and os.path.getsize(dest) > 0:
        if embed_metadata:
            try:
                embed_pdf_metadata(
                    dest,
                    title=str(item.get("title") or ""),
                    author=str(item.get("author") or ""),
                    subject=", ".join(str(value) for value in item.get("labels") or []),
                    keywords=", ".join(_tags(item)),
                    publisher=PUBLISHER,
                    publication_date=str(item.get("year") or ""),
                    write_xmp=True,
                    backup=embed_backup,
                )
            except Exception as exc:
                LOG.warning("[metadata] failed %s: %s", item.get("slug"), exc)
        return _manifest_record(item, status=Status.SKIPPED, file_path=dest)

    try:
        if item.get("drive_id"):
            body = _download_drive_file(str(item["drive_id"]), timeout_s=timeout_s)
            with open(dest, "wb") as downloaded:
                downloaded.write(body)
        else:
            download_to_path(
                source,
                dest,
                timeout_s=timeout_s,
                retries=retries,
                backoff_s=backoff_s,
                insecure_ssl=insecure_ssl,
            )
            with open(dest, "rb") as downloaded:
                if downloaded.read(5) != b"%PDF-":
                    raise RuntimeError("downloaded response is not a PDF")
        if embed_metadata:
            embed_pdf_metadata(
                dest,
                title=str(item.get("title") or ""),
                author=str(item.get("author") or ""),
                subject=", ".join(str(value) for value in item.get("labels") or []),
                keywords=", ".join(_tags(item)),
                publisher=PUBLISHER,
                publication_date=str(item.get("year") or ""),
                write_xmp=True,
                backup=embed_backup,
            )
        return _manifest_record(item, status=Status.DOWNLOADED, file_path=dest)
    except _AccessDeniedError as exc:
        LOG.warning("[file] skipped %s: %s", item.get("slug"), exc)
        return _manifest_record(item, status=Status.SKIPPED, error=str(exc))
    except Exception as exc:
        LOG.warning("[file] failed %s: %s", item.get("slug"), exc)
        return _manifest_record(item, status=Status.FAILED, error=str(exc))


def download_files(
    posts: Sequence[Dict[str, Any]],
    *,
    files_dir: str,
    timeout_s: int,
    retries: int,
    backoff_s: float,
    sleep_s: float,
    insecure_ssl: bool,
    embed_metadata: bool,
    embed_backup: bool,
    concurrency: int,
) -> List[BookRecord]:
    downloadable = [item for item in posts if item.get("download_url")]
    LOG.info("processing %d downloadable file(s)", len(downloadable))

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
            iter_with_progress(downloadable, desc="files", log_every=20), start=1
        ):
            records.append(worker(item))
            if sleep_s > 0 and index < len(downloadable):
                time.sleep(sleep_s)
        return records
    return run_parallel(downloadable, worker, concurrency=concurrency)


def write_outputs(
    *, out_dir: str, meta: Dict[str, Any], posts: Sequence[Dict[str, Any]]
) -> None:
    os.makedirs(out_dir, exist_ok=True)
    rows = [dict(item) for item in posts]
    write_json(os.path.join(out_dir, "books.json"), {"meta": meta, "books": rows})
    csv_rows = []
    for item in rows:
        row = dict(item)
        row["labels"] = "|".join(str(value) for value in item.get("labels") or [])
        csv_rows.append(row)
    fields = stable_field_order(
        csv_rows,
        preferred=[
            "id",
            "slug",
            "title",
            "author",
            "year",
            "published",
            "publication_year",
            "updated",
            "labels",
            "description",
            "cover_url",
            "source_url",
            "download_url",
            "drive_id",
        ],
    )
    write_csv(os.path.join(out_dir, "books.csv"), csv_rows, fieldnames=fields)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scrape the Pustaka Agraria Blogger collection"
    )
    add_out_dir_args(parser, default=DEFAULT_OUT_DIR)
    parser.add_argument("--files-dir", default=DEFAULT_FILES_DIR)
    parser.add_argument("--page-size", type=int, default=DEFAULT_PAGE_SIZE)
    parser.add_argument("--limit", type=int, default=None)
    add_http_args(parser)
    parser.add_argument(
        "--download-files",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Download missing files (default: enabled)",
    )
    parser.add_argument(
        "--no-embed-pdf-metadata",
        action="store_true",
        help="Do not embed metadata in downloaded PDFs",
    )
    parser.add_argument(
        "--embed-backup", action="store_true", help="Create .bak before embedding"
    )
    return parser


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    args = build_parser().parse_args()
    meta, posts = fetch_posts(
        page_size=args.page_size,
        limit=args.limit,
        timeout_s=args.timeout_s,
        retries=args.retries,
        backoff_s=args.backoff_s,
        sleep_s=args.sleep_s,
        insecure_ssl=args.insecure_ssl,
    )
    write_outputs(out_dir=args.out_dir, meta=meta, posts=posts)
    LOG.info("fetched %d posts (%d downloadable)", len(posts), sum(bool(p.get("download_url")) for p in posts))

    if args.download_files:
        records = download_files(
            posts,
            files_dir=args.files_dir,
            timeout_s=args.timeout_s,
            retries=args.retries,
            backoff_s=args.backoff_s,
            sleep_s=args.sleep_s,
            insecure_ssl=args.insecure_ssl,
            embed_metadata=not args.no_embed_pdf_metadata,
            embed_backup=args.embed_backup,
            concurrency=args.concurrency,
        )
        write_manifest(
            records,
            out_dir=args.out_dir,
            json_name="files_manifest.json",
            csv_name="files_manifest.csv",
        )
        LOG.info("wrote manifest for %d downloadable file(s)", len(records))


if __name__ == "__main__":
    main()
