#!/usr/bin/env python3
"""
Scraper for https://masasilam.com/api/books (MasasilaM).

API shape:
  { "result": "Success", "code": 200, "data": { "page", "limit", "total", "list": [ ... ] } }

Pagination: ?page=1&limit=12
"""

from __future__ import annotations

import argparse
import logging
import math
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from pustaka.cli import add_http_args
from pustaka.http import download_to_path, http_get_json
from pustaka.io import slugify as _pustaka_slugify
from pustaka.io import (
    stable_field_order,
    write_csv,
    write_json,
)
from pustaka.parallel import run_parallel
from pustaka.progress import iter_with_progress

BASE_URL = "https://masasilam.com/api/books"
DEFAULT_LIMIT = 50
LOG = logging.getLogger(__name__)


def _build_url(page: int, limit: int) -> str:
    return f"{BASE_URL}?page={page}&limit={limit}"


def _tags_from_book(b: Dict[str, Any]) -> List[str]:
    tags: List[str] = []
    cat = b.get("category")
    if cat:
        tags.append(str(cat))
    genres = b.get("genres")
    if genres and isinstance(genres, str):
        for part in re.split(r"\s*,\s*", genres):
            if part and part not in tags:
                tags.append(part)
    return tags


def _slugify(s: str, *, max_len: int = 80) -> str:
    """Backwards-compatible alias for ``pustaka.io.slugify`` with a 80-char cap."""
    return _pustaka_slugify(s, max_len=max_len)


def scrape_books(
    *,
    limit: int,
    start_page: int,
    end_page: Optional[int],
    timeout_s: int,
    retries: int,
    backoff_s: float,
    sleep_s: float,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    first_url = _build_url(start_page, limit)
    first = http_get_json(
        first_url, timeout_s=timeout_s, retries=retries, backoff_s=backoff_s
    )

    if first.get("code") != 200 and first.get("result") != "Success":
        raise RuntimeError(f"API error: {first}")

    data = first.get("data") or {}
    total = int(data.get("total", 0))
    total_pages = max(1, math.ceil(total / limit)) if total else 1

    if end_page is None:
        end_page = total_pages
    end_page = int(end_page)
    if start_page < 1:
        raise ValueError("--start-page must be >= 1")
    if end_page < start_page:
        raise ValueError("--end-page must be >= start-page")

    books: List[Dict[str, Any]] = []
    meta = {
        "base_url": BASE_URL,
        "limit": limit,
        "total": total,
        "totalPages": total_pages,
        "start_page": start_page,
        "end_page": end_page,
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }

    for page in iter_with_progress(
        range(start_page, end_page + 1), desc="pages", log_every=10
    ):
        url = _build_url(page, limit)
        payload = (
            first
            if page == start_page
            else http_get_json(
                url, timeout_s=timeout_s, retries=retries, backoff_s=backoff_s
            )
        )
        d = payload.get("data") or {}
        page_list = d.get("list") or []
        for item in page_list:
            row = dict(item)
            row["source_page"] = page
            books.append(row)
        if sleep_s > 0 and page != end_page:
            time.sleep(sleep_s)

    return meta, books


def write_outputs(
    *, out_dir: str, meta: Dict[str, Any], books: List[Dict[str, Any]]
) -> None:
    """Write books.json (with the meta envelope) and books.csv."""
    write_json(os.path.join(out_dir, "books.json"), {"meta": meta, "books": books})

    preferred = [
        "id",
        "title",
        "slug",
        "authorNames",
        "category",
        "genres",
        "publisher",
        "publicationYear",
        "fileUrl",
        "fileFormat",
        "coverImageUrl",
        "description",
        "language",
        "publishedAt",
        "source",
        "source_page",
    ]
    fieldnames = stable_field_order(books, preferred=preferred)
    write_csv(os.path.join(out_dir, "books.csv"), books, fieldnames=fieldnames)


def _download_one_book(
    b: Dict[str, Any],
    *,
    books_dir: str,
    timeout_s: int,
    retries: int,
    backoff_s: float,
) -> Dict[str, Any]:
    """Download a single book's file. Returns a manifest row dict."""
    file_url = b.get("fileUrl")
    bid = b.get("id")
    title = str(b.get("title") or "")
    author = str(b.get("authorNames") or "")
    category = str(b.get("category") or "")
    tags = _tags_from_book(b)
    fmt = b.get("fileFormat") or "bin"
    if isinstance(fmt, str):
        fmt = fmt.lower().lstrip(".")
    else:
        fmt = "bin"
    slug = str(b.get("slug") or _slugify(str(b.get("title") or "book")))

    if not file_url:
        return {
            "book_id": bid,
            "title": title,
            "author": author,
            "category": category,
            "tags": tags,
            "source_url": None,
            "file_path": None,
            "file_format": fmt,
            "status": "failed",
            "error": "no fileUrl",
        }

    prefix = f"{bid}-{slug}"
    dest = os.path.join(books_dir, f"{prefix}.{fmt}")

    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        return {
            "book_id": bid,
            "title": title,
            "author": author,
            "category": category,
            "tags": tags,
            "source_url": str(file_url),
            "file_path": dest,
            "file_format": fmt,
            "status": "skipped",
        }

    try:
        download_to_path(
            str(file_url),
            dest,
            timeout_s=timeout_s,
            retries=retries,
            backoff_s=backoff_s,
        )
        return {
            "book_id": bid,
            "title": title,
            "author": author,
            "category": category,
            "tags": tags,
            "source_url": str(file_url),
            "file_path": dest,
            "file_format": fmt,
            "status": "downloaded",
        }
    except Exception as e:
        return {
            "book_id": bid,
            "title": title,
            "author": author,
            "category": category,
            "tags": tags,
            "source_url": str(file_url),
            "file_path": None,
            "file_format": fmt,
            "status": "failed",
            "error": str(e),
        }


def download_books(
    *,
    books_dir: str,
    books: List[Dict[str, Any]],
    timeout_s: int,
    retries: int,
    backoff_s: float,
    sleep_s: float,
    concurrency: int = 1,
) -> List[Dict[str, Any]]:
    """Download all book files. ``concurrency`` controls parallelism."""
    os.makedirs(books_dir, exist_ok=True)
    total = len(books)
    LOG.info("downloading %d book file(s) with concurrency=%d", total, concurrency)

    def _worker(b: Dict[str, Any]) -> Dict[str, Any]:
        LOG.info("book id=%s", b.get("id"))
        return _download_one_book(
            b,
            books_dir=books_dir,
            timeout_s=timeout_s,
            retries=retries,
            backoff_s=backoff_s,
        )

    if concurrency <= 1:
        out: List[Dict[str, Any]] = []
        for i, b in enumerate(books, start=1):
            if sleep_s > 0 and i > 1:
                time.sleep(sleep_s)
            out.append(_worker(b))
        return out

    return run_parallel(books, _worker, concurrency=concurrency)


def write_books_manifest(*, books_dir: str, manifest: List[Dict[str, Any]]) -> None:
    """Write both the JSON and CSV manifest, with stable column order."""
    os.makedirs(books_dir, exist_ok=True)

    # Normalize tags lists -> "|" joined for the CSV row.
    rows: List[Dict[str, Any]] = []
    for row in manifest:
        r = dict(row)
        t = r.get("tags")
        if isinstance(t, list):
            r["tags"] = "|".join(str(x) for x in t if x)
        rows.append(r)

    write_json(os.path.join(books_dir, "books_manifest.json"), manifest)
    fields = stable_field_order(
        rows,
        preferred=[
            "book_id",
            "title",
            "author",
            "category",
            "tags",
            "source_url",
            "file_path",
            "file_format",
            "status",
            "error",
        ],
    )
    write_csv(os.path.join(books_dir, "books_manifest.csv"), rows, fieldnames=fields)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    p = argparse.ArgumentParser(description="Scrape masasilam.com /api/books")
    p.add_argument(
        "--out-dir",
        default="output/masasilam",
        help="Directory for books.json / books.csv",
    )
    p.add_argument(
        "--limit", type=int, default=DEFAULT_LIMIT, help="Page size (API limit param)"
    )
    p.add_argument("--start-page", type=int, default=1)
    p.add_argument("--end-page", type=int, default=None)
    add_http_args(p)

    p.add_argument(
        "--download-books",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Download missing files from each book fileUrl into --books-dir (default: enabled).",
    )
    p.add_argument(
        "--books-dir",
        default="output/masasilam/files",
        help="Where downloaded files go",
    )
    p.add_argument("--books-sleep-s", type=float, default=0.05)

    args = p.parse_args()

    meta, books = scrape_books(
        limit=args.limit,
        start_page=args.start_page,
        end_page=args.end_page,
        timeout_s=args.timeout_s,
        retries=args.retries,
        backoff_s=args.backoff_s,
        sleep_s=args.sleep_s,
    )

    LOG.info(
        "Fetched %d books (total=%d, pages=%d)",
        len(books),
        meta["total"],
        meta["totalPages"],
    )
    write_outputs(out_dir=args.out_dir, meta=meta, books=books)
    LOG.info("Wrote: %s and books.csv", os.path.join(args.out_dir, "books.json"))

    if args.download_books:
        LOG.info("Downloading into: %s", args.books_dir)
        manifest = download_books(
            books_dir=args.books_dir,
            books=books,
            timeout_s=args.timeout_s,
            retries=args.retries,
            backoff_s=args.backoff_s,
            sleep_s=args.books_sleep_s,
            concurrency=args.concurrency,
        )
        write_books_manifest(books_dir=args.books_dir, manifest=manifest)
        LOG.info(
            "Wrote manifest: %s", os.path.join(args.books_dir, "books_manifest.json")
        )


if __name__ == "__main__":
    main()
