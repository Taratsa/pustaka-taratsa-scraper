"""Focused tests for the KontraS publication scraper."""

from __future__ import annotations

import json

from scrape_kontras._download import build_tags, download_single
from scrape_kontras._output import write_outputs
from scrape_kontras._search import (
    extract_drive_file_id,
    parse_catalog_page,
    parse_detail_page,
)
from pustaka.manifest import Status


CARD_HTML = """
<article id="post-123" class="dgbm_post_item category-buku tag-ham tag-kebebasan">
  <h2 class="dg_bm_title"><a href="/publikasi/demo/">Demo &amp; Book</a></h2>
  <span class="published">Jun 30, 2026</span>
  <span class="categories"><a rel="tag" href="/category/buku/">Buku</a></span>
  <img data-berqwpsrc="https://static.example.test/demo.jpg">
</article>
"""

DETAIL_HTML = """
<html><head>
  <meta property="og:description" content="Official Demo description">
  <meta property="og:image" content="https://static.example.test/demo.jpg">
  <meta property="article:published_time" content="2026-06-30T10:00:00+07:00">
  <meta property="article:modified_time" content="2026-07-01T10:00:00+07:00">
  <meta property="article:section" content="Buku">
  <meta property="article:tag" content="HAM">
</head><body>
  <h1 class="entry-title">Demo &amp; Book</h1>
  <div class="et_pb_post_content"><p>Long body fallback.</p></div>
  <a href="https://drive.google.com/file/d/abc_DEF-123/view?usp=sharing">Download</a>
</body></html>
"""


def _item() -> dict:
    parsed = parse_catalog_page(CARD_HTML, category="buku")[0]
    parsed.update(parse_detail_page(DETAIL_HTML, source_url="https://kontras.org/publikasi/demo/"))
    parsed["slug"] = "123-demo-book"
    parsed["category"] = "Buku"
    return parsed


def test_parse_catalog_card_and_tags() -> None:
    cards = parse_catalog_page(CARD_HTML, category="buku")
    assert len(cards) == 1
    assert cards[0]["id"] == "123"
    assert cards[0]["title"] == "Demo & Book"
    assert cards[0]["source_url"] == "https://kontras.org/publikasi/demo/"
    assert cards[0]["category"] == "Buku"
    assert cards[0]["tags"] == ["ham", "kebebasan"]
    assert cards[0]["cover_url"].endswith("demo.jpg")


def test_parse_detail_metadata_and_drive_link() -> None:
    item = parse_detail_page(
        DETAIL_HTML, source_url="https://kontras.org/publikasi/demo/"
    )
    assert item["title"] == "Demo & Book"
    assert item["published"] == "2026-06-30T10:00:00+07:00"
    assert item["publication_date"] == "2026-06-30"
    assert item["section"] == "Buku"
    assert item["tags"] == ["HAM"]
    assert item["drive_id"] == "abc_DEF-123"
    assert item["download_url"].startswith("https://drive.google.com/file/d/")


def test_drive_id_variants_and_generated_tags() -> None:
    assert extract_drive_file_id(
        "https://drive.google.com/file/d/abc_DEF-123/view?usp=sharing"
    ) == "abc_DEF-123"
    assert extract_drive_file_id(
        "https://drive.usercontent.google.com/download?id=abc_DEF-123&export=download"
    ) == "abc_DEF-123"
    tags = build_tags({"category": "Buku", "tags": ["HAM", "Buku"]})
    assert tags == ["Buku", "HAM", "https://kontras.org/"]


def test_missing_download_is_explicit_failure(tmp_path) -> None:
    record = download_single(
        {"id": "4386", "title": "Kwitangologi #12", "slug": "4386-kwitangologi-12"},
        files_dir=str(tmp_path),
    )
    assert record.status is Status.FAILED
    assert record.error == "no downloadable file"
    assert record.file_path is None


def test_write_outputs_emits_json_csv_and_calibre_import(tmp_path) -> None:
    item = _item()
    write_outputs(
        out_dir=str(tmp_path),
        meta={"count": 1, "download_count": 1},
        items=[item],
    )
    books = json.loads((tmp_path / "books.json").read_text())
    assert books["meta"]["count"] == 1
    assert books["books"][0]["tags"][-1] == "https://kontras.org/"
    assert "tags" in (tmp_path / "books.csv").read_text().splitlines()[0]
    calibre = (tmp_path / "calibre_import.csv").read_text()
    assert "identifier:kontras.org" in calibre
    assert "Demo & Book" in calibre
