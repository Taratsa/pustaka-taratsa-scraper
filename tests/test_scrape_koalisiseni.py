"""Focused tests for the Koalisi Seni scraper."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import scrape_koalisiseni as scraper

from pustaka.manifest import Status


def _listing_html() -> str:
    # Mirrors the server-rendered WPBakery grid markup of
    # https://koalisiseni.or.id/advokasi/penelitian/
    return """
    <html><body><div class="vc_pageable-slide-wrapper">
    <div class="vc_grid-item vc_clearfix vc_col-sm-6 vc_grid-item-zone-c-right">
      <div class="vc_grid-item-mini vc_clearfix vc_custom_1715665764497">
        <div class="vc_gitem-animated-block">
          <div class="vc_gitem-zone vc_gitem-zone-a vc_custom_1715665647559 featured-image-acf-field"
               style="background-image: url('https://koalisiseni.or.id/wp-content/uploads/2026/06/cover-teater.png') !important;">
            <img decoding="async" class="vc_gitem-zone-img"
                 src="https://koalisiseni.or.id/wp-content/uploads/2026/06/cover-teater.png"
                 alt="Diam-Diam Merugikan: Situasi Hak Cipta Teater di Indonesia" loading="lazy">
          </div>
        </div>
        <div class="vc_gitem-zone vc_gitem-zone-c vc_custom_1708834524722">
          <div class="vc_gitem-row vc_row vc_gitem-row-position-top">
            <div field_65b7d096331d1 class="vc_gitem-acf penelitian_tahunterbit field_65b7d096331d1">2026</div>
            <div class="vc_custom_heading vc_gitem-post-data vc_gitem-post-data-source-post_title">
              <h3 style="font-size: 16px;">Diam-Diam Merugikan: Situasi Hak Cipta Teater di Indonesia</h3>
            </div>
            <div field_65b7d0dc331d2 class="vc_gitem-acf penelitian_deskripsi field_65b7d0dc331d2">Konsep hak cipta yang menekankan kepemilikan individu.</div>
            <div id="field_65b7d0fb331d3" class="type-url vc_sw-acf button-lanjut-baca vc_sw-align-left field_65b7d0fb331d3">
              <a href="https://drive.google.com/file/d/1ItAask1QJhoEJLzVXWekCChb5v041Jbx/view?usp=drive_link">Lanjut baca</a>
            </div>
          </div>
        </div>
      </div>
    </div>
    <div class="vc_grid-item vc_clearfix vc_col-sm-6 vc_grid-item-zone-c-right">
      <div class="vc_grid-item-mini vc_clearfix vc_custom_1715665764497">
        <div class="vc_gitem-animated-block">
          <div class="vc_gitem-zone vc_gitem-zone-a vc_custom_1715665647559 featured-image-acf-field">
            <img class="vc_gitem-zone-img"
                 src="https://koalisiseni.or.id/wp-content/uploads/2025/01/cover-mbg.png"
                 alt="MBG &#8211; Mencoba Bertahan dalam Gelap" loading="lazy">
          </div>
        </div>
        <div class="vc_gitem-zone vc_gitem-zone-c vc_custom_1708834524722">
          <div class="vc_gitem-row vc_row vc_gitem-row-position-top">
            <div field_65b7d096331d1 class="vc_gitem-acf penelitian_tahunterbit field_65b7d096331d1">2026</div>
            <div class="vc_custom_heading vc_gitem-post-data vc_gitem-post-data-source-post_title">
              <h3>MBG &#8211; Mencoba Bertahan dalam Gelap: Laporan Kebebasan Berkesenian 2025</h3>
            </div>
            <div field_65b7d0dc331d2 class="vc_gitem-acf penelitian_deskripsi field_65b7d0dc331d2">Berbagai tragedi yang kita alami pada 2025.</div>
            <div class="type-url vc_sw-acf button-lanjut-baca">
              <a href="https://drive.google.com/file/d/19jHMCtuE2paWqZbtEP_N66Wm_bD1zQK1/view?usp=sharing">Lanjut baca</a>
            </div>
          </div>
        </div>
      </div>
    </div>
    </div></body></html>
    """


def _card() -> dict:
    return parse_single(_listing_html())[0]


def parse_single(html: str) -> list:
    return [scraper._normalize_card(card) for card in scraper.parse_cards(html)]


def test_parse_cards_extracts_fields() -> None:
    items = parse_single(_listing_html())
    assert len(items) == 2

    first = items[0]
    assert first["title"] == "Diam-Diam Merugikan: Situasi Hak Cipta Teater di Indonesia"
    assert first["year"] == "2026"
    assert first["drive_id"] == "1ItAask1QJhoEJLzVXWekCChb5v041Jbx"
    assert first["id"] == "1ItAask1QJhoEJLzVXWekCChb5v041Jbx"
    assert first["slug"] == "diam-diam-merugikan-situasi-hak-cipta-teater-di-indonesia"
    assert first["cover_url"].endswith("cover-teater.png")
    assert "Konsep hak cipta" in first["description"]
    assert first["source_url"] == scraper.LISTING_URL

    second = items[1]
    # HTML entities in titles (e.g. &#8211;) must be decoded.
    assert second["title"].startswith("MBG \u2013 Mencoba Bertahan")
    assert second["drive_id"] == "19jHMCtuE2paWqZbtEP_N66Wm_bD1zQK1"


def test_parse_cards_ignores_markup_outside_grid() -> None:
    html = '<html><body><div class="vc_grid-item-mini"><div>not a card</div></div></body></html>'
    assert parse_single(html) == []


def test_extract_drive_id_variants() -> None:
    assert scraper._extract_drive_id(
        "https://drive.google.com/open?id=some-file_1"
    ) == "some-file_1"
    assert scraper._extract_drive_id(
        "https://docs.google.com/document/d/abc123/edit"
    ) == "abc123"
    assert scraper._extract_drive_id("https://example.test/book.pdf") is None


def test_fetch_items(monkeypatch) -> None:
    seen: list[str] = []

    def fake_get_text(url: str, **_: object) -> str:
        seen.append(url)
        return _listing_html()

    monkeypatch.setattr(scraper, "http_get_text", fake_get_text)
    meta, items = scraper.fetch_items(
        limit=1,
        timeout_s=1,
        retries=0,
        backoff_s=0,
        insecure_ssl=False,
    )
    assert seen == [scraper.LISTING_URL]
    assert meta["item_count"] == 1
    assert len(items) == 1
    assert items[0]["title"].startswith("Diam-Diam Merugikan")


def test_fetch_items_rejects_bad_limit() -> None:
    import pytest

    with pytest.raises(ValueError):
        scraper.fetch_items(
            limit=0, timeout_s=1, retries=0, backoff_s=0, insecure_ssl=False
        )


def test_download_single_skips_existing(tmp_path: Path) -> None:
    item = scraper._normalize_card(_card())
    dest = tmp_path / scraper._download_filename(item)
    dest.write_bytes(b"%PDF-existing")
    record = scraper.download_single(
        item,
        files_dir=str(tmp_path),
        timeout_s=1,
        retries=0,
        backoff_s=0,
        insecure_ssl=False,
        embed_metadata=False,
        embed_backup=False,
    )
    assert record.status is Status.SKIPPED
    assert record.file_path == str(dest)
    # The listing has no per-publication authors; the institution is credited.
    assert record.author == "Koalisi Seni"


def test_download_single_fails_without_download_url(tmp_path: Path) -> None:
    item = scraper._normalize_card({"title": "Tanpa Tautan", "year": "2024"})
    record = scraper.download_single(
        item,
        files_dir=str(tmp_path),
        timeout_s=1,
        retries=0,
        backoff_s=0,
        insecure_ssl=False,
        embed_metadata=False,
        embed_backup=False,
    )
    assert record.status is Status.FAILED
    assert "no downloadable file" in record.error


def test_download_single_skips_access_denied(tmp_path: Path, monkeypatch) -> None:
    """A Google Drive sign-in / permission redirect must be skipped, not failed."""

    def fake_drive(_file_id: str, *, timeout_s: int) -> bytes:
        raise scraper._AccessDeniedError("Google Drive access denied (file is not public)")

    monkeypatch.setattr(scraper, "_download_drive_file", fake_drive)
    item = scraper._normalize_card(_card())
    record = scraper.download_single(
        item,
        files_dir=str(tmp_path),
        timeout_s=1,
        retries=0,
        backoff_s=0,
        insecure_ssl=False,
        embed_metadata=False,
        embed_backup=False,
    )
    assert record.status is Status.SKIPPED
    assert record.file_path is None
    assert "access denied" in record.error


def test_download_drive_file_detects_signin_redirect(monkeypatch) -> None:
    """A redirect to accounts.google.com must raise _AccessDeniedError."""

    class _FakeResponse:
        def __init__(self, url: str, content_type: str, body: bytes) -> None:
            self._url = url
            self.headers = {"Content-Type": content_type}
            self._body = body

        def geturl(self) -> str:
            return self._url

        def read(self) -> bytes:
            return self._body

        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

    class _FakeOpener:
        def open(self, _request: object, timeout: int = 0) -> _FakeResponse:
            return _FakeResponse(
                "https://accounts.google.com/v3/signin/identifier",
                "text/html; charset=utf-8",
                b"<html><head><title>Sign in</title></head></html>",
            )

    monkeypatch.setattr(
        scraper.urllib.request, "build_opener", lambda *_a: _FakeOpener()
    )
    import pytest

    with pytest.raises(scraper._AccessDeniedError):
        scraper._download_drive_file("some_drive_id", timeout_s=5)


def test_download_drive_file_detects_download_refusal(monkeypatch) -> None:
    """Drive's "Can't download" page (view-only file) must be a skip, not a PDF error."""

    class _FakeResponse:
        headers = {"Content-Type": "text/html; charset=utf-8"}

        def geturl(self) -> str:
            return "https://drive.google.com/uc?export=download&id=some_drive_id"

        def read(self) -> bytes:
            return b"<title>Google Drive - Can&#39;t download file</title>"

        def __enter__(self) -> "_FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

    class _FakeOpener:
        def open(self, _request: object, timeout: int = 0) -> _FakeResponse:
            return _FakeResponse()

    monkeypatch.setattr(
        scraper.urllib.request, "build_opener", lambda *_a: _FakeOpener()
    )
    with pytest.raises(scraper._AccessDeniedError) as excinfo:
        scraper._download_drive_file("some_drive_id", timeout_s=5)
    assert "view-only" in str(excinfo.value)


def test_write_outputs(tmp_path: Path) -> None:
    item = scraper._normalize_card(_card())
    scraper.write_outputs(
        out_dir=str(tmp_path), meta={"item_count": 1}, items=[item]
    )
    payload = json.loads((tmp_path / "books.json").read_text(encoding="utf-8"))
    assert payload["meta"]["item_count"] == 1
    assert payload["books"][0]["drive_id"] == "1ItAask1QJhoEJLzVXWekCChb5v041Jbx"
    csv_text = (tmp_path / "books.csv").read_text(encoding="utf-8")
    assert "Diam-Diam Merugikan" in csv_text
