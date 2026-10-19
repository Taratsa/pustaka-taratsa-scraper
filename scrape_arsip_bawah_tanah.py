#!/usr/bin/env python3
"""
Scraper for https://archive.org/details/@arsip_bawah_tanah?and%5B%5D=mediatype%3A%22texts%22

The page is a user account (not a collection), so ``advancedsearch``
does not match the ``@handle``. This scraper queries the ``uploader``
field with the account's email via the official ``internetarchive``
library (one paginated search replaces the private SPA endpoint the
hyphen scraper used), fetches per-item file lists from
``archive.org/metadata/<ident>``, then downloads the best PDF/EPUB with
the library's retrying transport and published-MD5 verification, and
embeds metadata.

The implementation lives in the ``scrape_arsip_bawah_tanah`` package;
this module is just the entry point.

Outputs in ``--out-dir``:
  - ``books.json`` / ``books.csv`` — full per-item metadata cache
  - ``calibre_import.csv`` — Calibre-ready CSV with ``#tags`` column
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from typing import Any, Dict, List, Optional

from scrape_arsip_bawah_tanah import (
    ACCOUNT_ID,
    MEDIATYPE_FILTER,
    PUBLISHER,
    UPLOADER_EMAIL,
)
from scrape_arsip_bawah_tanah._download import download_single
from scrape_arsip_bawah_tanah._output import flush_outputs, write_files_manifest
from scrape_arsip_bawah_tanah._search import (
    enrich_all_items_files,
    fetch_all_via_search_api,
    item_to_row,
)

LOG = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    p = argparse.ArgumentParser(
        description=(
            f"Scrape archive.org account {ACCOUNT_ID} filtered to "
            f"mediatype={MEDIATYPE_FILTER}"
        )
    )
    p.add_argument(
        "--out-dir", default="output/arsip_bawah_tanah", help="books.json / books.csv"
    )
    # Account overrides: the module constants are just the default source.
    p.add_argument(
        "--account",
        default=None,
        help=f"archive.org account handle (default: {ACCOUNT_ID})",
    )
    p.add_argument(
        "--uploader-email",
        default=None,
        help="account's uploader email, the searchable key (default: package value)",
    )
    p.add_argument(
        "--publisher",
        default=None,
        help=f"publisher stamped into embedded metadata (default: {PUBLISHER})",
    )
    p.add_argument("--timeout-s", type=int, default=60)
    p.add_argument("--retries", type=int, default=3)
    p.add_argument(
        "--force-refresh",
        action="store_true",
        help="Re-fetch metadata for ALL items (not just new ones).",
    )
    p.add_argument(
        "--enrich-workers",
        type=int,
        default=4,
        help="Parallel workers for per-item archive.org/metadata file fetch.",
    )
    p.add_argument(
        "--download-pdfs",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Download missing PDFs into --files-dir (default: enabled).",
    )
    p.add_argument("--files-dir", default="output/arsip_bawah_tanah/files")
    p.add_argument(
        "--no-embed-pdf-metadata",
        action="store_true",
        help="Do not embed title/author/subject/keywords (+XMP) into downloaded PDFs",
    )
    p.add_argument(
        "--skip-embed-on-cache",
        action="store_true",
        help="Skip re-embedding PDF metadata when the file is already on disk.",
    )
    p.add_argument(
        "--embed-backup", action="store_true", help="Create .bak before embedding"
    )
    p.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Cap the number of items processed (for smoke tests).",
    )
    args = p.parse_args()

    # Resolve account overrides ONCE, then rebind them in every submodule
    # that captured the package constants at import time. Without this the
    # listing query and the embedded publisher would keep pointing at the
    # package default account.
    account = args.account or ACCOUNT_ID
    uploader_email = args.uploader_email or UPLOADER_EMAIL
    publisher = args.publisher or PUBLISHER
    if (account, uploader_email, publisher) != (ACCOUNT_ID, UPLOADER_EMAIL, PUBLISHER):
        import scrape_arsip_bawah_tanah._download as _dl
        import scrape_arsip_bawah_tanah._output as _out
        import scrape_arsip_bawah_tanah._search as _se

        _se.ACCOUNT_ID = account
        _se.UPLOADER_EMAIL = uploader_email
        _dl.PUBLISHER = publisher
        _out.ACCOUNT_ID = account
        _out.PUBLISHER = publisher
        LOG.info("target account overridden -> %s (%s)", account, uploader_email)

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

    # 1. Discover items via the SPA's account_details endpoint.
    LOG.info(
        "fetching items for %s (mediatype=%s) ...",
        account,
        MEDIATYPE_FILTER,
    )
    raw_hits = fetch_all_via_search_api(retries=args.retries)
    LOG.info("found %d items total", len(raw_hits))

    if args.limit:
        raw_hits = raw_hits[: args.limit]
        LOG.info("--limit applied: processing %d items", len(raw_hits))

    # 2. Convert SPA hits to flat rows.
    all_items: List[Dict[str, Any]] = []
    manifest: List[Dict[str, Any]] = []
    n = len(raw_hits)
    to_enrich: List[Dict[str, Any]] = []
    cached_items: List[Dict[str, Any]] = []

    for i, hit in enumerate(raw_hits, start=1):
        row = item_to_row(hit)
        ident = row["archive_identifier"]
        if args.force_refresh or ident not in existing_items:
            to_enrich.append(row)
        else:
            cached = existing_items[ident]
            # Back-compat: re-enrich if older cache lacks file info.
            if "_best_file" not in cached or cached.get("_ebext_files") is None:
                to_enrich.append(row)
            else:
                cached_items.append(cached)

    # 3. Fetch per-item file lists in parallel (the SPA payload doesn't
    #    include file names; we need them to pick a downloadable file).
    LOG.info(
        "fetching per-item file lists for %d items (%d cached) ...",
        len(to_enrich),
        len(cached_items),
    )
    enrich_all_items_files(
        to_enrich, retries=args.retries, max_workers=args.enrich_workers
    )

    # 4. Stitch back together preserving the discovery order.
    enriched_by_ident = {row["archive_identifier"]: row for row in to_enrich}
    cached_by_ident = {row["archive_identifier"]: row for row in cached_items}
    for hit in raw_hits:
        # Flat advancedsearch docs (internetarchive lib) OR the SPA's
        # {"fields": {...}} envelope — accept both, as item_to_row does.
        f = hit.get("fields") or hit
        ident = f.get("identifier", "")
        row = enriched_by_ident.get(ident) or cached_by_ident.get(ident)
        if row is not None:
            all_items.append(row)
            if i_log := (raw_hits.index(hit) + 1) % 50 == 0:
                LOG.info(
                    "[%d/%d] %s | %s",
                    raw_hits.index(hit) + 1,
                    n,
                    ident,
                    row.get("mediatype"),
                )

    # 5. Optionally download + embed.
    if args.download_pdfs:
        for i, item in enumerate(all_items, start=1):
            file_manifest = download_single(
                item=item,
                files_dir=files_dir,
                embed_metadata=not args.no_embed_pdf_metadata,
                embed_backup=args.embed_backup,
                index=i,
                total=n,
                skip_embed_on_cache=args.skip_embed_on_cache,
            )
            if file_manifest:
                manifest.append(file_manifest)

    # 6. Final flush.
    meta = {
        "account_id": account,
        "mediatype_filter": MEDIATYPE_FILTER,
        "item_count": len(all_items),
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    flush_outputs(args.out_dir, all_items, manifest, meta=meta)
    LOG.info("done: %d items, %d files processed", len(all_items), len(manifest))
    write_files_manifest(files_dir=files_dir, manifest=manifest)
    LOG.info("wrote: %s", os.path.join(files_dir, "files_manifest.json"))


if __name__ == "__main__":
    main()
