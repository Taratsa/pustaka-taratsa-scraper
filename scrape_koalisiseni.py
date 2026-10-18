#!/usr/bin/env python3
"""Scrape the Koalisi Seni "Penelitian dan Terbitan" collection.

The listing page (https://koalisiseni.or.id/advokasi/penelitian/) is a
static WordPress/WPBakery grid that server-renders every publication
card. Each card carries an ACF year, title, description, cover image,
and a "Lanjut baca" link pointing straight at a Google Drive PDF.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import time
import urllib.request
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from typing import Any, Dict, List, Optional, Sequence, Tuple

from pustaka.cli import add_http_args, add_out_dir_args
from pustaka.config import get_layout
from pustaka.http import download_to_path, http_get_text
from pustaka.io import slugify, stable_field_order, write_csv, write_json
from pustaka.manifest import BookRecord, Status, write_manifest
from pustaka.parallel import run_parallel
from pustaka.pdf import embed_pdf_metadata
from pustaka.progress import iter_with_progress

LOG = logging.getLogger(__name__)

BASE_URL = "https://koalisiseni.or.id"
LISTING_URL = f"{BASE_URL}/advokasi/penelitian/"
PUBLISHER = "Koalisi Seni"
PROVENANCE_TAG = f"{BASE_URL}/"

_LAYOUT = get_layout("koalisiseni")
DEFAULT_OUT_DIR = _LAYOUT.out_dir
DEFAULT_FILES_DIR = _LAYOUT.files_dir


class _CardParser(HTMLParser):
    """Extract publication cards from the WPBakery ``vc_basic_grid``.

    Each card is a ``div.vc_grid-item`` containing, among WPBakery
    wrapper markup, an ACF year div (``penelitian_tahunterbit``), a post
    title block (``vc_gitem-post-data-source-post_title``), an ACF
    description div (``penelitian_deskripsi``), a cover ``img``
    (``vc_gitem-zone-img``), and a Drive link inside the
    ``button-lanjut-baca`` div.
    """

    _FIELD_CLASSES = {
        "year": "penelitian_tahunterbit",
        "title": "vc_gitem-post-data-source-post_title",
        "description": "penelitian_deskripsi",
        "download": "button-lanjut-baca",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: List[Dict[str, str]] = []
        self._depth = 0
        self._card_depth = 0
        self._card: Optional[Dict[str, str]] = None
        self._capture_key: Optional[str] = None
        self._capture_depth = 0
        self._capture_parts: List[str] = []

    @staticmethod
    def _classes(attrs: Sequence[Tuple[str, Optional[str]]]) -> List[str]:
        values = {key.lower(): value for key, value in attrs if value is not None}
        return str(values.get("class") or "").split()

    def handle_starttag(
        self, tag: str, attrs: List[Tuple[str, Optional[str]]]
    ) -> None:
        classes = self._classes(attrs)
        if tag == "div":
            self._depth += 1
            if self._card is None and "vc_grid-item" in classes:
                self._card = {}
                self._card_depth = self._depth
                return
            if self._card is not None and self._capture_key is None:
                for key, marker in self._FIELD_CLASSES.items():
                    if marker in classes:
                        self._capture_key = key
                        self._capture_depth = self._depth
                        self._capture_parts = []
                        break
        elif self._card is not None:
            values = {key.lower(): value for key, value in attrs if value}
            if tag == "img" and "vc_gitem-zone-img" in classes:
                self._card.setdefault("cover_url", str(values.get("src") or ""))
            elif tag == "a" and self._capture_key == "download":
                href = str(values.get("href") or "")
                if href:
                    self._card["download_url"] = href

    def handle_data(self, data: str) -> None:
        if self._capture_key is not None:
            self._capture_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag != "div":
            return
        if self._capture_key is not None and self._depth == self._capture_depth:
            text = " ".join(" ".join(self._capture_parts).split())
            assert self._card is not None  # noqa: S101 - capture implies card
            self._card[self._capture_key] = text
            self._capture_key = None
            self._capture_parts = []
        if self._card is not None and self._depth == self._card_depth:
            self.cards.append(self._card)
            self._card = None
        self._depth -= 1


def _extract_drive_id(url: str) -> Optional[str]:
    patterns = (
        r"drive\.google\.com/file/d/([A-Za-z0-9_-]+)",
        r"drive\.google\.com/(?:open|uc)\?[^#]*\bid=([A-Za-z0-9_-]+)",
        r"docs\.google\.com/[^/]+/d/([A-Za-z0-9_-]+)",
    )
    for pattern in patterns:
        match = re.search(pattern, url, flags=re.IGNORECASE)
        if match:
            return match.group(1)
    return None


def parse_cards(html: str) -> List[Dict[str, str]]:
    """Return raw field dicts for every grid card in ``html``."""
    parser = _CardParser()
    parser.feed(html)
    parser.close()
    return parser.cards


def _normalize_card(card: Dict[str, str]) -> Dict[str, Any]:
    title = str(card.get("title") or "").strip()
    download_url = str(card.get("download_url") or "").strip()
    drive_id = _extract_drive_id(download_url) or ""
    slug = slugify(title) or drive_id or "koalisiseni-item"
    return {
        "id": drive_id or slug,
        "slug": slug,
        "title": title,
        "year": str(card.get("year") or "").strip(),
        "description": str(card.get("description") or "").strip(),
        "cover_url": str(card.get("cover_url") or "").strip(),
        "source_url": LISTING_URL,
        "download_url": download_url,
        "drive_id": drive_id,
    }


def fetch_items(
    *,
    limit: Optional[int],
    timeout_s: int,
    retries: int,
    backoff_s: float,
    insecure_ssl: bool,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    if limit is not None and limit < 1:
        raise ValueError("--limit must be >= 1")
    html = http_get_text(
        LISTING_URL,
        timeout_s=timeout_s,
        retries=retries,
        backoff_s=backoff_s,
        insecure_ssl=insecure_ssl,
    )
    items = [_normalize_card(card) for card in parse_cards(html)]
    if limit is not None:
        items = items[:limit]
    meta = {
        "base_url": BASE_URL,
        "listing_url": LISTING_URL,
        "publisher": PUBLISHER,
        "item_count": len(items),
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    return meta, items


def _tags(item: Dict[str, Any]) -> List[str]:
    return [PROVENANCE_TAG]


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
        decoded = body.decode("utf-8", errors="replace")
        token_match = re.search(r"confirm=([0-9A-Za-z_-]+)", decoded)
        if token_match:
            query = f"export=download&confirm={token_match.group(1)}&id={file_id}"
            request = urllib.request.Request(
                f"https://drive.google.com/uc?{query}", headers=headers, method="GET"
            )
            with opener.open(request, timeout=timeout_s) as response:
                body = response.read()
                final_url = response.geturl()
        elif "can&#39;t download" in decoded.lower() or "can't download" in decoded.lower():
            raise _AccessDeniedError(
                "Google Drive refused the download (file is view-only or quota-limited)"
            )

    if "accounts.google.com" in final_url or b"accounts.google.com" in body:
        raise _AccessDeniedError("Google Drive access denied (file is not public)")
    if not body.startswith(b"%PDF-"):
        raise RuntimeError("Google Drive response is not a PDF")
    return body


def _author(item: Dict[str, Any]) -> str:
    """The listing carries no per-publication authors; credit the institution."""
    return PUBLISHER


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
        author=_author(item),
        status=status,
        file_path=file_path,
        source_url=str(item.get("source_url") or ""),
        error=error,
        extra={
            "id": item.get("id"),
            "year": item.get("year", ""),
            "author": _author(item),
            "publisher": PUBLISHER,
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
                    author=_author(item),
                    subject=PUBLISHER,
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
                author=_author(item),
                subject=PUBLISHER,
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
    items: Sequence[Dict[str, Any]],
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
    downloadable = [item for item in items if item.get("download_url")]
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
    *, out_dir: str, meta: Dict[str, Any], items: Sequence[Dict[str, Any]]
) -> None:
    os.makedirs(out_dir, exist_ok=True)
    rows = [dict(item) for item in items]
    write_json(os.path.join(out_dir, "books.json"), {"meta": meta, "books": rows})
    fields = stable_field_order(
        rows,
        preferred=[
            "id",
            "slug",
            "title",
            "year",
            "description",
            "cover_url",
            "source_url",
            "download_url",
            "drive_id",
        ],
    )
    write_csv(os.path.join(out_dir, "books.csv"), rows, fieldnames=fields)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scrape the Koalisi Seni research and publications collection"
    )
    add_out_dir_args(parser, default=DEFAULT_OUT_DIR)
    parser.add_argument("--files-dir", default=DEFAULT_FILES_DIR)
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
    meta, items = fetch_items(
        limit=args.limit,
        timeout_s=args.timeout_s,
        retries=args.retries,
        backoff_s=args.backoff_s,
        insecure_ssl=args.insecure_ssl,
    )
    write_outputs(out_dir=args.out_dir, meta=meta, items=items)
    LOG.info(
        "fetched %d items (%d downloadable)",
        len(items),
        sum(bool(i.get("download_url")) for i in items),
    )

    if args.download_files:
        records = download_files(
            items,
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
