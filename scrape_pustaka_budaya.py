#!/usr/bin/env python3
"""Command-line entry point for the Pustaka Budaya scraper."""

from __future__ import annotations

import argparse
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional

import requests

from pustaka.cli import add_http_args, add_out_dir_args
from pustaka.config import get_layout
from pustaka.progress import iter_with_progress
from scrape_pustaka_budaya._download import csrf_token, download_single
from scrape_pustaka_budaya._output import write_files_manifest, write_outputs
from scrape_pustaka_budaya._search import fetch_catalog, fetch_detail

from scrape_pustaka_budaya import PUBLISHER
LOG = logging.getLogger(__name__)
_LAYOUT = get_layout("pustaka_budaya")
DEFAULT_OUT_DIR = _LAYOUT.out_dir
DEFAULT_FILES_DIR = _LAYOUT.files_dir
SESSION_COOKIE_ENV = "PUSTAKA_BUDAYA_COOKIE"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scrape Pustaka Budaya books after borrowing them"
    )
    add_out_dir_args(parser, default=DEFAULT_OUT_DIR)
    parser.add_argument("--files-dir", default=DEFAULT_FILES_DIR)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--session-cookie",
        default="",
        help="Raw browser cookie string or file path; defaults to "
        "$PUSTAKA_BUDAYA_COOKIE. Never store credentials in source control.",
    )
    parser.add_argument(
        "--download-pdfs",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Borrow and download PDFs (default: enabled)",
    )
    parser.add_argument("--no-embed-pdf-metadata", action="store_true")
    parser.add_argument("--embed-backup", action="store_true")
    parser.add_argument("--force-refresh", action="store_true")
    add_http_args(parser)
    return parser


def _read_cookie(value: str) -> str:
    if not value:
        value = os.environ.get(SESSION_COOKIE_ENV, "")
    if os.path.isfile(value):
        with open(value, encoding="utf-8") as f:
            value = f.read().strip()
    if not value.strip():
        raise SystemExit(
            "An authenticated browser cookie is required. Log in through the "
            "browser, then pass --session-cookie or set PUSTAKA_BUDAYA_COOKIE."
        )
    return value.strip()


def _new_session(cookie: str, *, insecure_ssl: bool) -> requests.Session:
    session = requests.Session()
    session.verify = not insecure_ssl
    session.headers.update(
        {
            "User-Agent": "Mozilla/5.0 (compatible; pustaka-taratsa-scraper/1.0)",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
    )
    for part in cookie.split(";"):
        if "=" not in part:
            continue
        name, value = part.strip().split("=", 1)
        session.cookies.set(name, value)
    return session


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = build_parser().parse_args()
    cookie = _read_cookie(args.session_cookie)
    session = _new_session(cookie, insecure_ssl=args.insecure_ssl)
    os.makedirs(args.out_dir, exist_ok=True)
    os.makedirs(args.files_dir, exist_ok=True)

    cards = fetch_catalog(
        session,
        limit=args.limit,
        timeout_s=args.timeout_s,
        retries=args.retries,
        backoff_s=args.backoff_s,
        sleep_s=args.sleep_s,
    )
    if args.limit is not None and args.limit < 1:
        raise SystemExit("--limit must be >= 1")
    LOG.info("discovered %d catalog books", len(cards))
    csrf_page = session.get(
        "https://pustakabudaya.id/catalog", timeout=args.timeout_s
    )
    csrf = csrf_token(csrf_page.text)
    if not csrf:
        raise SystemExit("Could not find CSRF token in the catalog page")

    books: List[Dict[str, Any]] = []
    records = []
    def _write_current_outputs() -> None:
        meta = {
            "source": PUBLISHER,
            "url": "https://pustakabudaya.id/catalog",
            "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "count": len(books),
            "downloaded": sum(r.status.value == "downloaded" for r in records),
            "skipped": sum(r.status.value == "skipped" for r in records),
            "failed": sum(r.status.value == "failed" for r in records),
        }
        write_outputs(out_dir=args.out_dir, meta=meta, items=books)
        write_files_manifest(out_dir=args.out_dir, records=records)

    for card in iter_with_progress(cards, desc="Pustaka Budaya", log_every=10):
        book_id = card["id"]
        detail: Dict[str, str]
        try:
            detail = fetch_detail(
                session,
                book_id,
                timeout_s=args.timeout_s,
                retries=args.retries,
                backoff_s=args.backoff_s,
            )
        except Exception as exc:  # noqa: BLE001 - preserve catalog row
            LOG.warning("%s metadata failed: %s", book_id, exc)
            detail = {}
        item: Dict[str, Any] = dict(card)
        item.update(detail)
        item["id"] = book_id
        item["source_url"] = card.get(
            "source_url", f"https://pustakabudaya.id/books/{book_id}"
        )
        item["slug"] = card.get("slug") or book_id
        item["publisher"] = PUBLISHER
        item["subject"] = "Koleksi Pustaka Budaya"
        item["collection"] = "pustaka_budaya"
        books.append(item)
        if args.download_pdfs:
            record = download_single(
                item,
                session=session,
                csrf=csrf,
                files_dir=args.files_dir,
                timeout_s=args.timeout_s,
                retries=args.retries,
                backoff_s=args.backoff_s,
                embed_metadata=not args.no_embed_pdf_metadata,
                embed_backup=args.embed_backup,
            )
        else:
            from pustaka.manifest import BookRecord, Status

            record = BookRecord(
                slug=str(item["slug"]),
                title=str(item.get("title") or ""),
                author=str(item.get("author") or ""),
                status=Status.SKIPPED,
                source_url=str(item["source_url"]),
                error="metadata-only run",
                extra={
                    "id": item["id"],
                    "publisher": item["publisher"],
                    "subject": item["subject"],
                    "collection": item["collection"],
                },
            )
        records.append(record)
        _write_current_outputs()

    _write_current_outputs()
    meta = {
        "source": PUBLISHER,
        "url": "https://pustakabudaya.id/catalog",
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "count": len(books),
        "downloaded": sum(r.status.value == "downloaded" for r in records),
        "skipped": sum(r.status.value == "skipped" for r in records),
        "failed": sum(r.status.value == "failed" for r in records),
    }
    LOG.info(
        "done: %d books; %d downloaded, %d skipped, %d failed",
        meta["count"],
        meta["downloaded"],
        meta["skipped"],
        meta["failed"],
    )



if __name__ == "__main__":
    main()
