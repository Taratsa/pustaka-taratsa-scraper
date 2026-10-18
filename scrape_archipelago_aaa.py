#!/usr/bin/env python3
"""
Scraper for https://archive.org/details/@archipelago-anti-authoritarian-archive/

Uses the `internetarchive` Python library for metadata retrieval.
Searches via archive.org advanced search API using the uploader email.

This scraper:
  1. Searches for items by uploader email via archive.org API.
  2. For each item, fetches full metadata via internetarchive.get_item().
  3. Optionally downloads PDF files.
  4. Writes books.json + books.csv + optional files manifest.

The actual implementation lives in the ``scrape_archipelago_aaa``
package; this module is just the entry point.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from typing import Any, Dict, List, Optional

from scrape_archipelago_aaa import ACCOUNT_ID, PUBLISHER, UPLOADER_EMAIL
from scrape_archipelago_aaa._download import download_single
from scrape_archipelago_aaa._output import flush_outputs, write_files_manifest
from scrape_archipelago_aaa._search import (
    fetch_single_item,
    get_all_identifiers_via_api,
)

LOG = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    p = argparse.ArgumentParser(
        description="Scrape an archive.org account via uploader email"
    )
    p.add_argument(
        "--account-id",
        default=ACCOUNT_ID,
        help=f"archive.org account page identifier (default: {ACCOUNT_ID})",
    )
    p.add_argument(
        "--uploader-email",
        default=UPLOADER_EMAIL,
        help=f"Uploader email used in advancedsearch (default: {UPLOADER_EMAIL})",
    )
    p.add_argument("--mediatype", help="Optional archive.org media type filter")
    p.add_argument(
        "--publisher",
        default=PUBLISHER,
        help="Fallback publisher name used in embedded PDF metadata",
    )
    p.add_argument(
        "--out-dir", default="output/archipelago-aaa", help="books.json / books.csv"
    )
    p.add_argument("--timeout-s", type=int, default=60)
    p.add_argument("--retries", type=int, default=3)
    p.add_argument(
        "--sleep-s",
        type=float,
        default=0.05,
        help="Deprecated — unused, kept for compat",
    )
    p.add_argument(
        "--max-workers",
        type=int,
        default=16,
        help="Deprecated — sequential per-item processing",
    )

    p.add_argument(
        "--force-refresh",
        action="store_true",
        help="Re-fetch metadata for ALL items (not just new ones).",
    )

    p.add_argument(
        "--download-pdfs",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Download missing PDFs into --files-dir (default: enabled).",
    )
    p.add_argument("--files-dir", default="output/archipelago-aaa/files")
    p.add_argument("--pdfs-sleep-s", type=float, default=0.1)
    p.add_argument(
        "--no-embed-pdf-metadata",
        action="store_true",
        help="Do not embed title/author/subject/keywords (+XMP) into downloaded PDFs",
    )
    p.add_argument(
        "--skip-embed-on-cache",
        action="store_true",
        help="Skip re-embedding PDF metadata when the file is already on disk (skips fresh downloads cleanly).",
    )
    p.add_argument(
        "--embed-backup", action="store_true", help="Create .bak before embedding"
    )
    args = p.parse_args()

    books_json_path = os.path.join(args.out_dir, "books.json")
    files_dir = args.files_dir
    os.makedirs(files_dir, exist_ok=True)

    # Load existing items to enable incremental fetch.
    existing_items: Dict[str, Dict[str, Any]] = {}
    if args.force_refresh:
        LOG.info("--force-refresh set: ignoring existing cache")
    elif os.path.exists(books_json_path):
        with open(books_json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        existing_items = {
            item["archive_identifier"]: item for item in data.get("books", [])
        }
        LOG.info(
            "loaded %d existing items from %s", len(existing_items), books_json_path
        )

    # Discover identifiers (this tells us about new items since the last run).
    LOG.info("searching archive.org for uploader=%s ...", args.uploader_email)
    all_identifiers = get_all_identifiers_via_api(
        uploader_email=args.uploader_email,
        mediatype=args.mediatype,
        retries=args.retries,
    )
    LOG.info("found %d items total", len(all_identifiers))

    # Per-item sequential processing: fetch → download → embed → flush.
    all_items: List[Dict[str, Any]] = []
    manifest: List[Dict[str, Any]] = []
    n = len(all_identifiers)

    for i, ident in enumerate(all_identifiers, start=1):
        # 1. Get item metadata (fetch fresh, or use cache).
        if args.force_refresh or ident not in existing_items:
            row = fetch_single_item(ident, args.retries)
            if row is None:
                LOG.warning("%d/%d %s | FAILED metadata fetch, skipping", i, n, ident)
                continue
            item = row
            if i % 50 == 0 or i == 1:
                LOG.info(
                    "%d/%d %s | %s | RESTRICTED=%s",
                    i,
                    n,
                    ident,
                    item["mediatype"],
                    bool(item["access_restricted_item"]),
                )
        else:
            cached = existing_items[ident]
            # Back-compat: items cached before _best_file existed must be re-fetched.
            if "_best_file" not in cached or cached.get("_ebext_files") is None:
                row = fetch_single_item(ident, args.retries)
                if row is None:
                    LOG.warning(
                        "%d/%d %s | FAILED metadata re-fetch, skipping", i, n, ident
                    )
                    continue
                item = row
                if i % 50 == 0 or i == 1:
                    LOG.info(
                        "%d/%d %s | %s | RESTRICTED=%s",
                        i,
                        n,
                        ident,
                        item["mediatype"],
                        bool(item["access_restricted_item"]),
                    )
            else:
                item = cached

        all_items.append(item)

        if args.download_pdfs:
            file_manifest = download_single(
                item=item,
                files_dir=files_dir,
                default_publisher=args.publisher,
                embed_metadata=not args.no_embed_pdf_metadata,
                embed_backup=args.embed_backup,
                index=i,
                total=n,
                skip_embed_on_cache=args.skip_embed_on_cache,
            )
            if file_manifest:
                manifest.append(file_manifest)
    # Final flush with the canonical meta envelope.
    meta = {
        "account_id": args.account_id,
        "uploader_email": args.uploader_email,
        "mediatype": args.mediatype,
        "publisher": args.publisher,
        "item_count": len(all_items),
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    flush_outputs(args.out_dir, all_items, manifest, meta=meta)
    LOG.info("done: %d items, %d files processed", len(all_items), len(manifest))
    write_files_manifest(files_dir=files_dir, manifest=manifest)
    LOG.info("wrote: %s", os.path.join(files_dir, "files_manifest.json"))


if __name__ == "__main__":
    main()
