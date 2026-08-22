"""Focused tests for the ICNC Indonesian resource scraper."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import scrape_nonviolent_conflict as scraper


def test_parser_extracts_cards_description_and_media() -> None:
    html = """
    <div class="search-item">
      <div class="resource-title-eng"><h2><a href="/resource/demo/">Demo</a></h2></div>
      <div class="resource-contributor"><p>Source title<br>Oleh Jane Doe</p><p>Publisher, 2020</p></div>
      <a class="resource-link resource-shortcut upload" href="/uploads/demo.pdf">Download</a>
    </div>
    """
    cards = scraper.parse_resource_cards(html)
    assert len(cards) == 1
    assert cards[0]["description"] == "Source title\nOleh Jane Doe\n\nPublisher, 2020"
    assert cards[0]["resource_url"] == f"{scraper.BASE_URL}/resource/demo/"
    assert cards[0]["media"][0]["kind"] == "pdf"


def test_media_kind_does_not_treat_non_pdf_upload_as_pdf() -> None:
    upload = ["resource-link", "resource-shortcut", "upload"]
    assert scraper._media_kind(upload, "https://example.test/file.doc") == "link"
    assert scraper._media_kind(upload, "https://example.test/file.pdf?x=1") == "pdf"
    assert scraper._media_kind(
        ["resource-link", "resource-shortcut", "film"],
        "https://example.test/watch/",
    ) == "film"


def test_card_metadata_extracts_author_publication_and_translation_dates() -> None:
    metadata = scraper._card_metadata(
        "The Trifecta (Indonesian)\n\nOleh Hardy Merriman\n"
        "opendemocracy.net, November 19, 2010\n"
        "Translation: JPD Systems, October 2017\n10 pages"
    )
    assert metadata["author"] == "Hardy Merriman"
    assert metadata["publisher"] == "opendemocracy.net"
    assert metadata["year"] == "2010"
    assert metadata["publication_date"] == "2010-11-19"
    assert metadata["translation_date"] == "2017-10"
    assert metadata["pages"] == "10"


def test_card_metadata_supports_month_only_and_runtime() -> None:
    metadata = scraper._card_metadata(
        "Film (Bahasa Indonesia)\n\nDirector Name\n"
        "A Film Company, April 2008\n75 minutes"
    )
    assert metadata["publisher"] == "A Film Company"
    assert metadata["publication_date"] == "2008-04"
    assert metadata["duration_minutes"] == "75"


def test_normalize_card_filters_pdf_and_keeps_non_pdf_metadata_only() -> None:
    cards = scraper.parse_resource_cards(
        '<div class="search-item"><h2><a href="/resource/link/">Link</a></h2>'
        '<div class="resource-contributor">Published by ICNC</div>'
        '<a class="resource-link resource-shortcut" href="/glossary/">Open</a></div>'
    )
    item = scraper._normalize_card(cards[0])
    assert item["media_type"] == "link"
    assert item["pdf_url"] == ""
    assert item["publisher"] == scraper.PUBLISHER


def test_parse_library_page_reads_facetwp_pager() -> None:
    page = """
    <div class="search-item"><h2><a href="/resource/a/">A</a></h2></div>
    <script>window.FWP_JSON = {"preload_data":{"settings":{"pager":{"total_pages":2,"total_rows":16}}}};</script>
    """
    cards, total_pages, total_rows = scraper.parse_library_page(page)
    assert len(cards) == 1
    assert total_pages == 2
    assert total_rows == 16


def test_fetch_library_honors_limit_and_pagination(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = {
        scraper._library_page_url(1): (
            '<div class="search-item"><h2><a href="/resource/a/">A</a></h2></div>'
            '<script>window.FWP_JSON={"preload_data":{"settings":{"pager":{"total_pages":2,"total_rows":2}}}};</script>'
        ),
        scraper._library_page_url(2): (
            '<div class="search-item"><h2><a href="/resource/b/">B</a></h2></div>'
            '<script>window.FWP_JSON={"preload_data":{"settings":{"pager":{"total_pages":2,"total_rows":2}}}};</script>'
        ),
    }
    requested = []

    def fake_get(url: str, **kwargs: object) -> str:
        requested.append(url)
        return pages[url]

    monkeypatch.setattr(scraper, "http_get_text", fake_get)
    meta, items = scraper.fetch_library(limit=2, sleep_s=0)
    assert [item["id"] for item in items] == ["a", "b"]
    assert requested == [scraper._library_page_url(1), scraper._library_page_url(2)]
    assert meta["total_available"] == 2


def test_write_outputs_creates_project_csvs(tmp_path: Path) -> None:
    item = scraper._normalize_card(
        scraper.parse_resource_cards(
            '<div class="search-item"><h2><a href="/resource/a/">A</a></h2>'
            '<div class="resource-contributor">Oleh Jane Doe<br>Publisher, 2020</div>'
            '<a class="resource-link resource-shortcut upload" href="/a.pdf">Download</a></div>'
        )[0]
    )
    scraper.write_outputs(out_dir=str(tmp_path), meta={"total": 1}, items=[item])
    assert json.loads((tmp_path / "books.json").read_text())["books"][0]["title"] == "A"
    assert (tmp_path / "books.csv").exists()
    assert (tmp_path / "calibre_import.csv").exists()
