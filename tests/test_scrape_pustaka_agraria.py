"""Focused tests for the Pustaka Agraria scraper."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import scrape_pustaka_agraria as scraper

from pustaka.manifest import Status


def _entry() -> dict:
    return {
        "id": {"$t": "tag:blogger.com,1999:blog-1.post-12345"},
        "published": {"$t": "2025-06-01T12:00:00.000+07:00"},
        "updated": {"$t": "2025-06-02T12:00:00.000+07:00"},
        "title": {"$t": "Buku Reforma Agraria"},
        "author": [{"name": {"$t": "KPA"}}],
        "category": [{"term": "Agraria"}, {"term": "Hukum"}],
        "link": [
            {
                "rel": "alternate",
                "href": "https://www.pustakaagraria.or.id/2025/06/buku.html",
            }
        ],
        "content": {
            "$t": """
                <a href="https://example.test/cover.png"><img src="https://example.test/cover.png"></a>
                <p>Deskripsi buku reforma agraria.</p>
                <iframe src="https://drive.google.com/file/d/abc_DEF-123/preview"></iframe>
            """
        },
    }


def test_normalize_blogger_entry() -> None:
    item = scraper._normalize_entry(_entry())
    assert item["id"] == "12345"
    assert item["slug"] == "buku-reforma-agraria"
    assert item["title"] == "Buku Reforma Agraria"
    assert item["author"] == "KPA"
    assert item["year"] == "2025"
    assert item["labels"] == ["Agraria", "Hukum"]
    assert item["drive_id"] == "abc_DEF-123"
    assert item["download_url"].endswith("/abc_DEF-123/preview")
    assert item["cover_url"] == "https://example.test/cover.png"
    assert "Deskripsi buku" in item["description"]


def test_parse_bibliographic_fields() -> None:
    parsed = scraper._parse_content(
        "<p>Pengarang</p><p>Friedrich A. Hayek</p>"
        "<p>Editor</p><p>Samsudin Berlian</p>"
        "<p>Tahun terbit</p><p>2011</p>"
    )
    assert parsed["bibliographic_author"] == "Friedrich A. Hayek"
    assert parsed["editor"] == "Samsudin Berlian"
    assert parsed["publication_year"] == "2011"


def test_parse_direct_pdf_and_drive_urls() -> None:
    parsed = scraper._parse_content(
        '<a href="https://files.example.test/book.pdf?download=1">PDF</a>'
    )
    assert parsed["download_url"] == "https://files.example.test/book.pdf?download=1"
    assert parsed["drive_id"] == ""
    assert scraper._extract_drive_id(
        "https://drive.google.com/open?id=some-file_1"
    ) == "some-file_1"


def test_fetch_posts_paginates(monkeypatch) -> None:
    calls: list[str] = []
    first = _entry()
    second = _entry()
    second["id"] = {"$t": "tag:blogger.com,1999:blog-1.post-67890"}
    second["title"] = {"$t": "Buku Kedua"}

    payloads = [
        {
            "feed": {
                "openSearch$totalResults": {"$t": "2"},
                "entry": [first],
                "link": [{"rel": "next"}],
            }
        },
        {
            "feed": {
                "openSearch$totalResults": {"$t": "2"},
                "entry": [second],
                "link": [],
            }
        },
    ]

    def fake_get(url: str, **_: object) -> dict:
        calls.append(url)
        return payloads.pop(0)

    monkeypatch.setattr(scraper, "http_get_json", fake_get)
    meta, posts = scraper.fetch_posts(
        page_size=1,
        limit=None,
        timeout_s=1,
        retries=0,
        backoff_s=0,
        sleep_s=0,
        insecure_ssl=False,
    )
    assert [post["id"] for post in posts] == ["12345", "67890"]
    assert meta["total_available"] == 2
    assert meta["pages_fetched"] == 2
    assert "start-index=1" in calls[0]
    assert "start-index=2" in calls[1]


def test_download_single_skips_existing(tmp_path: Path) -> None:
    item = scraper._normalize_entry(_entry())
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


def test_download_single_skips_access_denied(tmp_path: Path, monkeypatch) -> None:
    """A Google Drive sign-in / permission redirect must be skipped, not failed."""

    def fake_drive(_file_id: str, *, timeout_s: int) -> bytes:
        raise scraper._AccessDeniedError("Google Drive access denied (file is not public)")

    monkeypatch.setattr(scraper, "_download_drive_file", fake_drive)
    item = scraper._normalize_entry(_entry())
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
    with pytest.raises(scraper._AccessDeniedError):
        scraper._download_drive_file("some_drive_id", timeout_s=5)


def test_write_outputs(tmp_path: Path) -> None:
    item = scraper._normalize_entry(_entry())
    scraper.write_outputs(out_dir=str(tmp_path), meta={"item_count": 1}, posts=[item])
    payload = json.loads((tmp_path / "books.json").read_text(encoding="utf-8"))
    assert payload["meta"]["item_count"] == 1
    assert payload["books"][0]["drive_id"] == "abc_DEF-123"
    csv_text = (tmp_path / "books.csv").read_text(encoding="utf-8")
    assert "Agraria|Hukum" in csv_text
