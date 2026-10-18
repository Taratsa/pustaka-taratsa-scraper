#!/usr/bin/env python3
"""Scrape KontraS books, zines, and fact sheets."""

from __future__ import annotations

import argparse
import logging

from pustaka.cli import add_http_args, add_out_dir_args
from pustaka.config import get_layout

from scrape_kontras._download import download_files
from scrape_kontras._output import write_files_manifest, write_outputs
from scrape_kontras._search import fetch_catalog

LOG = logging.getLogger(__name__)
_LAYOUT = get_layout("kontras")
DEFAULT_OUT_DIR = _LAYOUT.out_dir
DEFAULT_FILES_DIR = _LAYOUT.files_dir


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scrape KontraS books, zines, and fact sheets"
    )
    add_out_dir_args(parser, default=DEFAULT_OUT_DIR)
    parser.add_argument("--files-dir", default=DEFAULT_FILES_DIR)
    parser.add_argument("--limit", type=int, default=None)
    add_http_args(parser)
    parser.add_argument(
        "--download-pdfs",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Download official Google Drive PDFs (default: enabled)",
    )
    parser.add_argument(
        "--no-embed-pdf-metadata",
        action="store_true",
        help="Do not embed PDF metadata",
    )
    parser.add_argument(
        "--embed-backup",
        action="store_true",
        help="Create .bak files before embedding PDF metadata",
    )
    return parser


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = build_parser().parse_args()
    meta, items = fetch_catalog(
        limit=args.limit,
        timeout_s=args.timeout_s,
        retries=args.retries,
        backoff_s=args.backoff_s,
        sleep_s=args.sleep_s,
        insecure_ssl=args.insecure_ssl,
        concurrency=args.concurrency,
    )
    write_outputs(out_dir=args.out_dir, meta=meta, items=items)
    LOG.info(
        "Fetched %d KontraS records (%d with official downloads).",
        len(items),
        meta.get("download_count", 0),
    )
    if not args.download_pdfs:
        return
    records = download_files(
        items,
        files_dir=args.files_dir,
        timeout_s=args.timeout_s,
        embed_metadata=not args.no_embed_pdf_metadata,
        embed_backup=args.embed_backup,
        concurrency=args.concurrency,
    )
    write_files_manifest(out_dir=args.out_dir, records=records)
    LOG.info("Wrote PDF manifest for %d record(s).", len(records))


if __name__ == "__main__":
    main()
