"""Focused tests for the Pustaka Budaya scraper.

Covers catalog/detail HTML parsing, signed-stream extraction, borrow handling,
tag generation, and output writing — using captured real markup shapes from
pustakabudaya.id.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scrape_pustaka_budaya._download import (
    BorrowError,
    build_tags,
    borrow_book,
    csrf_token,
    signed_stream_from_reader,
)
from scrape_pustaka_budaya._output import write_files_manifest, write_outputs
from scrape_pustaka_budaya._search import parse_catalog_page, parse_detail_page
from pustaka.manifest import Status

SAMPLE_CATALOG = """<!DOCTYPE html>
<html><body>
<form method="GET" action="https://pustakabudaya.id/catalog" class="filter-bar">
  <select name="sort"><option value="newest">Terbaru</option></select>
</form>
<div class="book-grid">
  <div class="cf-card-3d" data-index="0" data-cover="https://pustakabudaya.id/storage/covers/a.jpg">
    <img src="https://pustakabudaya.id/storage/covers/a.jpg" alt="Buku Satu">
    <div class="cf-card-body">
      <h4 class="cf-card-title-1">Buku Satu</h4>
      <p class="cf-card-title-2">Penulis Satu</p>
      <div class="cf-card-gold-bar"></div>
      <p class="cf-card-desc">Deskripsi buku satu.</p>
    </div>
    <a href="https://pustakabudaya.id/books/id-satu" class="cf-card-cta-btn">Lihat Koleksi</a>
  </div>
</div>
<div style="margin-top:36px"><nav role="navigation" aria-label="Pagination Navigation">
  <p>Menampilkan <strong>1</strong>-<strong>1</strong> dari <strong>13</strong> buku</p>
</nav></div>
</body></html>
"""
SAMPLE_STANDARD_CATALOG = """<!DOCTYPE html>
<html><body>
<div class="book-grid">
  <a href="https://pustakabudaya.id/books/id-dua" class="book-card">
    <div class="book-card-overlay-title">Buku Dua</div>
    <div class="book-card-overlay-author">Penulis Dua</div>
  </a>
</div>
<p>Menampilkan <strong>13</strong>–<strong>13</strong> dari <strong>13</strong> item</p>
</body></html>
"""



SAMPLE_DETAIL = """<!DOCTYPE html>
<html><body>
<a href="https://pustakabudaya.id/catalog">Kembali ke Katalog</a>
<div class="bd-cover"><img src="https://pustakabudaya.id/storage/covers/c.jpg" alt="Cover"></div>
<div class="bd-info">
  <span class="bd-badge bd-badge-available">● Tersedia</span>
  <h1 class="bd-title">Buku Satu: Edisi Lengkap</h1>
  <p class="bd-author">oleh Penulis Satu; Penulis Dua</p>
  <div class="bd-meta">
    <div class="bd-meta-item">882 halaman</div>
    <div class="bd-meta-item">Durasi pinjam: 30 hari</div>
  </div>
  <div class="bd-desc">Deskripsi lengkap buku.</div>
  <form action="https://pustakabudaya.id/books/id-satu/borrow" method="POST">
    <input type="hidden" name="_token" value="csrf-token-1">
    <button type="submit">Pinjam Buku · 30 Hari</button>
  </form>
</div>
</body></html>
"""

SAMPLE_READER = """<script type="module">
const BOOK_ID = "id-satu";
const STREAM_URL = "https:\\/\\/pustakabudaya.id\\/secure\\/books\\/id-satu\\/page\\/1?expires=1788184996&signature=e328c98057945cc1456beadec54a6ff083877c27dded8df724ae5f20d3079169";
let TOTAL_PAGES = 174;
const CSRF = "csrf-token-1";
</script>
"""


def test_parse_catalog_page_extracts_cards_and_total() -> None:
    cards, total = parse_catalog_page(SAMPLE_CATALOG)
    assert total == 13
    assert len(cards) == 1
    card = cards[0]
    assert card["id"] == "id-satu"
    assert card["title"] == "Buku Satu"
    assert card["author"] == "Penulis Satu"
    assert card["description"] == "Deskripsi buku satu."
    assert card["cover"] == "https://pustakabudaya.id/storage/covers/a.jpg"


def test_parse_catalog_page_empty_state() -> None:
    cards, total = parse_catalog_page(
        '<div class="book-grid"><div class="empty-state-wrap"></div></div>'
    )
    assert cards == []
    assert total is None
def test_parse_standard_catalog_cards_and_item_total() -> None:
    cards, total = parse_catalog_page(SAMPLE_STANDARD_CATALOG)
    assert total == 13
    assert cards == [
        {
            "id": "id-dua",
            "title": "Buku Dua",
            "author": "Penulis Dua",
            "description": "",
            "cover": "",
        }
    ]




def test_parse_detail_page_extracts_all_fields() -> None:
    detail = parse_detail_page(SAMPLE_DETAIL)
    assert detail["title"] == "Buku Satu: Edisi Lengkap"
    assert detail["author"] == "Penulis Satu; Penulis Dua"
    assert detail["pages"] == "882"
    assert detail["loan_days"] == "30"
    assert detail["description"] == "Deskripsi lengkap buku."
    assert detail["cover_url"] == "https://pustakabudaya.id/storage/covers/c.jpg"


def test_signed_stream_from_reader() -> None:
    url, pages = signed_stream_from_reader(SAMPLE_READER)
    assert url == (
        "https://pustakabudaya.id/secure/books/id-satu/page/1"
        "?expires=1788184996&signature=e328c98057945cc1456beadec54a6ff083877c27dded8df724ae5f20d3079169"
    )
    assert pages == 174


def test_signed_stream_missing() -> None:
    url, pages = signed_stream_from_reader("<html><body>no stream</body></html>")
    assert url is None
    assert pages is None


def test_csrf_token_from_html() -> None:
    html = '<meta name="csrf-token" content="abc123">'
    assert csrf_token(html) == "abc123"
    assert csrf_token("<html></html>") is None


def test_borrow_book_rejects_non_member_redirect() -> None:
    import requests

    class FakeResponse:
        status_code = 302
        headers = {"Location": "https://pustakabudaya.id/login"}
        text = ""

    class FakeSession:
        def post(self, *a, **k):
            return FakeResponse()

    with pytest.raises(BorrowError):
        borrow_book(FakeSession(), "id-satu", csrf="tok")
def test_borrow_book_accepts_catalog_redirect_as_existing_loan() -> None:
    class FakeResponse:
        status_code = 302
        headers = {"Location": "https://pustakabudaya.id/catalog"}
        text = ""

    class FakeSession:
        def post(self, *a, **k):
            return FakeResponse()

    assert borrow_book(FakeSession(), "id-satu", csrf="tok") == ""




def test_build_tags_dedupes_and_adds_provenance() -> None:
    tags = build_tags(
        {
            "subject": "Sejarah Indonesia",
            "collection": ["pustaka_budaya", "Pustaka Budaya"],
        }
    )
    assert "Sejarah Indonesia" in tags
    assert "pustaka_budaya" in tags
    assert "https://pustakabudaya.id/" in tags
    assert len(tags) == len(set(t.casefold() for t in tags))


def test_write_outputs_creates_all_artifacts(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    item = {
        "id": "id-1",
        "slug": "buku-satu",
        "title": "Buku Satu",
        "author": "P Satu",
        "description": "D",
        "pages": "100",
        "loan_days": "30",
        "cover_url": "https://pustakabudaya.id/storage/covers/a.jpg",
        "source_url": "https://pustakabudaya.id/books/id-1",
        "publisher": "Kementerian Kebudayaan Republik Indonesia",
        "subject": "Koleksi Pustaka Budaya",
        "collection": "pustaka_budaya",
    }
    meta = {"count": 1, "downloaded": 1, "skipped": 0, "failed": 0}
    write_outputs(out_dir=str(out_dir), meta=meta, items=[item])
    assert (out_dir / "books.json").exists()
    assert (out_dir / "books.csv").exists()
    assert (out_dir / "calibre_import.csv").exists()
    data = json.loads((out_dir / "books.json").read_text(encoding="utf-8"))
    assert data["meta"]["count"] == 1
    assert data["books"][0]["publisher"] == "Kementerian Kebudayaan Republik Indonesia"
    assert data["books"][0]["id"] == "id-1"
    csv_text = (out_dir / "books.csv").read_text(encoding="utf-8")
    assert "https://pustakabudaya.id/" in csv_text