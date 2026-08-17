#!/usr/bin/env python3
"""Scraper for https://perempuan.logosid.app/ (Ensiklopedia Perempuan).

The site exposes one complete JSON array per downloadable collection rather
than a paginated books API. Magazine, newspaper, and book records have PDF
previews. The site's article collection is intentionally not scraped.

The viewer's ``/api/views`` endpoint is deliberately not called. It changes
site analytics and is not needed to retrieve a PDF from ``/api/preview``.
"""

from __future__ import annotations

import argparse
import logging
import os
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote

from pustaka.cli import add_http_args, add_out_dir_args
from pustaka.config import get_layout
from pustaka.http import download_to_path, http_get_json
from pustaka.io import slugify, stable_field_order, write_csv, write_json
from pustaka.manifest import BookRecord, Status, write_manifest
from pustaka.parallel import run_parallel
from pustaka.pdf import embed_pdf_metadata
from pustaka.progress import iter_with_progress

LOG = logging.getLogger(__name__)

BASE_URL = "https://perempuan.logosid.app"
COLLECTION_ENDPOINTS = {
    "majalah": "/api/majalah",
    "koran": "/api/koran",
    "buku": "/api/buku",
}
COLLECTION_LABELS = {
    "majalah": "Majalah",
    "koran": "Koran",
    "buku": "Buku",
}
ALL_KINDS = tuple(COLLECTION_ENDPOINTS)
DOWNLOADABLE_KINDS = ALL_KINDS
PUBLISHER = "Logos ID"
PROVENANCE_TAG = "https://perempuan.logosid.app/"

_LAYOUT = get_layout("perempuan")
DEFAULT_OUT_DIR = _LAYOUT.out_dir
DEFAULT_FILES_DIR = _LAYOUT.files_dir


def _validate_kind(kind: str) -> str:
    if kind not in COLLECTION_ENDPOINTS:
        choices = ", ".join(ALL_KINDS)
        raise ValueError(f"unknown collection {kind!r}; choose one of {choices}")
    return kind


def _detail_url(kind: str, item_id: Any) -> str:
    """Return the human-facing reader URL for one collection item."""
    _validate_kind(kind)
    return f"{BASE_URL}/baca/{quote(kind, safe='')}/{quote(str(item_id), safe='')}"


def _preview_url(kind: str, item_id: Any) -> str:
    """Return the PDF preview URL for one downloadable item."""
    _validate_kind(kind)
    return f"{BASE_URL}/api/preview/{quote(kind, safe='')}/{quote(str(item_id), safe='')}"


def _author_for(item: Dict[str, Any]) -> str:
    return str(item.get("author") or "")


def _tags_for(item: Dict[str, Any]) -> List[str]:
    """Return stable provenance and collection tags for a downloaded PDF."""
    kind = str(item.get("kind") or "")
    return [PROVENANCE_TAG, COLLECTION_LABELS[kind]] if kind in COLLECTION_LABELS else [PROVENANCE_TAG]


def _normalize_item(kind: str, item: Dict[str, Any]) -> Dict[str, Any]:
    """Add common source URLs while preserving the API's original fields."""
    _validate_kind(kind)
    if "id" not in item:
        raise ValueError(f"{kind} item has no id: {item!r}")

    row = dict(item)
    row["kind"] = kind
    row["source_url"] = _detail_url(kind, item["id"])
    row["preview_url"] = _preview_url(kind, item["id"])
    return row


def fetch_collection(
    kind: str,
    *,
    timeout_s: int = 60,
    retries: int = 3,
    backoff_s: float = 0.5,
    insecure_ssl: bool = False,
) -> List[Dict[str, Any]]:
    """Fetch and validate one complete collection from the public API."""
    _validate_kind(kind)
    payload = http_get_json(
        f"{BASE_URL}{COLLECTION_ENDPOINTS[kind]}",
        timeout_s=timeout_s,
        retries=retries,
        backoff_s=backoff_s,
        insecure_ssl=insecure_ssl,
    )
    if not isinstance(payload, list):
        raise ValueError(
            f"{kind} API returned {type(payload).__name__}; expected a JSON list"
        )

    rows: List[Dict[str, Any]] = []
    for item in payload:
        if not isinstance(item, dict):
            LOG.warning("Skipping non-object %s item: %r", kind, item)
            continue
        rows.append(_normalize_item(kind, item))
    return rows


def scrape_collections(
    *,
    kinds: Sequence[str] = ALL_KINDS,
    limit: Optional[int] = None,
    timeout_s: int = 60,
    retries: int = 3,
    backoff_s: float = 0.5,
    sleep_s: float = 0.1,
    insecure_ssl: bool = False,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Fetch selected collections and return metadata plus normalized rows.

    ``limit`` is applied independently to each collection, which keeps a
    smoke run representative of all three downloadable API schemas.
    """
    selected = tuple(kinds)
    if not selected:
        raise ValueError("at least one collection is required")
    for kind in selected:
        _validate_kind(kind)
    if limit is not None and limit < 1:
        raise ValueError("--limit must be >= 1")

    fetched_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    books: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    for index, kind in enumerate(
        iter_with_progress(selected, desc="collections", log_every=1), start=1
    ):
        rows = fetch_collection(
            kind,
            timeout_s=timeout_s,
            retries=retries,
            backoff_s=backoff_s,
            insecure_ssl=insecure_ssl,
        )
        counts[kind] = len(rows)
        if limit is not None:
            rows = rows[:limit]
        books.extend(rows)
        if sleep_s > 0 and index < len(selected):
            time.sleep(sleep_s)

    meta = {
        "base_url": BASE_URL,
        "endpoints": {kind: COLLECTION_ENDPOINTS[kind] for kind in selected},
        "collections": list(selected),
        "counts": counts,
        "total": len(books),
        "limit_per_collection": limit,
        "fetched_at": fetched_at,
    }
    return meta, books


def _title_for(item: Dict[str, Any]) -> str:
    return str(item.get("title") or f"{item.get('kind', 'item')}-{item.get('id', '')}")


def _pdf_title_for(item: Dict[str, Any]) -> str:
    """Return a source-style issue title for magazine and newspaper records."""
    title = _title_for(item)
    kind = str(item.get("kind") or "")
    if kind == "koran":
        issue_number = str(item.get("no.") or "").strip()
        day = str(item.get("date") or "").strip()
        month = str(item.get("month") or "").strip()
        year = str(item.get("year") or "").strip()
        issue_date = "/".join(part for part in (day, month, year) if part)
        if issue_number and issue_date:
            return f"{title} — No. {issue_number} ({issue_date})"
        if issue_number:
            return f"{title} — No. {issue_number}"
        if issue_date:
            return f"{title} ({issue_date})"
        return title
    if kind != "majalah":
        return title
    number = str(item.get("number") or "").strip()
    year = str(item.get("year") or "").strip()
    if number and year:
        return f"{title} — No. {number} ({year})"
    if number:
        return f"{title} — No. {number}"
    if year:
        return f"{title} ({year})"
    return title


def _publisher_for(item: Dict[str, Any]) -> str:
    """Use the collection's displayed publication name as the PDF publisher."""
    kind = str(item.get("kind") or "")
    if kind in {"majalah", "koran"}:
        return str(item.get("title") or PUBLISHER)
    return PUBLISHER

def _pdf_filename(item: Dict[str, Any]) -> str:
    """Build a collision-resistant deterministic PDF filename."""
    kind = str(item.get("kind") or "item")
    item_id = str(item.get("id") or "unknown")
    return f"{slugify(kind)}-{slugify(item_id)}-{slugify(_title_for(item))}.pdf"


def _manifest_record(
    item: Dict[str, Any],
    *,
    status: Status,
    file_path: Optional[str] = None,
    error: str = "",
) -> BookRecord:
    kind = str(item.get("kind") or "")
    extra: Dict[str, Any] = {
        "id": item.get("id"),
        "kind": kind,
        "year": item.get("year", ""),
        "tags": _tags_for(item),
    }
    if "number" in item:
        extra["number"] = item["number"]
    if "no." in item:
        extra["issue_number"] = item["no."]
    if "month" in item:
        extra["month"] = item["month"]
    if "date" in item:
        extra["date"] = item["date"]
    return BookRecord(
        slug=slugify(f"{kind}-{item.get('id', '')}-{_title_for(item)}"),
        title=_title_for(item),
        author=_author_for(item),
        status=status,
        file_path=file_path,
        source_url=item.get("preview_url"),
        error=error,
        extra=extra,
    )


def _embed_metadata(item: Dict[str, Any], path: str, *, backup: bool) -> None:
    try:
        embed_pdf_metadata(
            path,
            title=_pdf_title_for(item),
            author=_author_for(item),
            subject=COLLECTION_LABELS[str(item.get("kind"))],
            keywords=", ".join(_tags_for(item)),
            publisher=_publisher_for(item),
            publication_date=str(item.get("year") or ""),
            write_xmp=True,
            backup=backup,
        )
    except Exception as exc:
        # A metadata failure should not discard an otherwise valid PDF.
        LOG.warning("[pdf-meta] failed %s: %s", os.path.basename(path), exc)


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
    """Download one PDF preview and return its manifest record."""
    kind = str(item.get("kind") or "")
    if kind not in DOWNLOADABLE_KINDS:
        return _manifest_record(
            item,
            status=Status.FAILED,
            error=f"collection {kind!r} has no PDF preview",
        )

    os.makedirs(files_dir, exist_ok=True)
    dest = os.path.join(files_dir, _pdf_filename(item))
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        if embed_metadata:
            _embed_metadata(item, dest, backup=embed_backup)
        return _manifest_record(item, status=Status.SKIPPED, file_path=dest)

    try:
        download_to_path(
            str(item.get("preview_url") or _preview_url(kind, item.get("id"))),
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
        LOG.warning("[pdf] failed %s: %s", _title_for(item), exc)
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
    """Download all selected PDF records, preserving input order."""
    pdf_items = [item for item in items if item.get("kind") in DOWNLOADABLE_KINDS]
    LOG.info("[pdf] downloading %d PDF(s) with concurrency=%d", len(pdf_items), concurrency)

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


def write_outputs(
    *, out_dir: str, meta: Dict[str, Any], books: Sequence[Dict[str, Any]]
) -> None:
    """Write the normalized metadata cache in JSON and CSV forms."""
    os.makedirs(out_dir, exist_ok=True)
    rows = [dict(book) for book in books]
    write_json(os.path.join(out_dir, "books.json"), {"meta": meta, "books": rows})
    fields = stable_field_order(
        rows,
        preferred=[
            "kind",
            "id",
            "title",
            "author",
            "year",
            "number",
            "issue_number",
            "month",
            "date",
            "no.",
            "image",
            "source_url",
            "preview_url",
        ],
    )
    write_csv(os.path.join(out_dir, "books.csv"), rows, fieldnames=fields)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    parser = argparse.ArgumentParser(
        description="Scrape perempuan.logosid.app collection metadata and PDF previews"
    )
    add_out_dir_args(parser, default=DEFAULT_OUT_DIR)
    add_http_args(parser)
    parser.add_argument(
        "--files-dir", default=DEFAULT_FILES_DIR, help="Where to write downloaded PDFs"
    )
    parser.add_argument(
        "--kind",
        dest="kinds",
        action="append",
        choices=ALL_KINDS,
        help="Collection to fetch (repeatable; default: all PDF collections)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limit each selected collection to the first N records",
    )
    parser.add_argument(
        "--download-pdfs",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Download PDF previews for all selected collections (default: enabled)",
    )
    parser.add_argument(
        "--no-embed-pdf-metadata",
        action="store_true",
        help="Do not embed title/author/subject/keywords metadata in PDFs",
    )
    parser.add_argument(
        "--embed-backup",
        action="store_true",
        help="Create .bak files before rewriting cached PDFs",
    )
    args = parser.parse_args()

    kinds = tuple(args.kinds) if args.kinds else ALL_KINDS
    meta, books = scrape_collections(
        kinds=kinds,
        limit=args.limit,
        timeout_s=args.timeout_s,
        retries=args.retries,
        backoff_s=args.backoff_s,
        sleep_s=args.sleep_s,
        insecure_ssl=args.insecure_ssl,
    )
    write_outputs(out_dir=args.out_dir, meta=meta, books=books)
    LOG.info("Fetched %d records across %d collection(s).", len(books), len(kinds))

    if not args.download_pdfs:
        LOG.info("PDF download disabled.")
        return

    records = download_pdfs(
        books,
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
            "kind",
            "id",
            "title",
            "author",
            "year",
            "number",
            "issue_number",
            "month",
            "date",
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
