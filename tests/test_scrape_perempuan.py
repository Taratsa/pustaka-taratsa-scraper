"""Focused tests for the Perempuan Logos scraper."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest

import scrape_perempuan as scraper
from pustaka.manifest import Status


def test_endpoint_and_preview_urls() -> None:
    assert scraper.COLLECTION_ENDPOINTS == {
        "majalah": "/api/majalah",
        "koran": "/api/koran",
        "buku": "/api/buku",
    }
    assert scraper._detail_url("majalah", "1") == (
        "https://perempuan.logosid.app/baca/majalah/1"
    )
    assert scraper._preview_url("buku", "2") == (
        "https://perempuan.logosid.app/api/preview/buku/2"
    )
    with pytest.raises(ValueError, match="unknown collection"):
        scraper._preview_url("artikel", "1")


def test_magazine_metadata_uses_publisher_and_issue_title() -> None:
    item = scraper._normalize_item(
        "majalah", {"id": "1", "title": "Api Kartini", "year": "1959", "number": "1"}
    )
    assert scraper._pdf_title_for(item) == "Api Kartini — No. 1 (1959)"
    assert scraper._publisher_for(item) == "Api Kartini"
    assert scraper._pdf_title_for({"kind": "buku", "title": "A book"}) == "A book"

def test_newspaper_metadata_uses_publication_title() -> None:
    item = scraper._normalize_item(
        "koran",
        {
            "id": "68",
            "title": "Soenting Melajoe",
            "year": "1914",
            "month": "1",
            "date": "9",
            "no.": "2",
        },
    )
    assert scraper._publisher_for(item) == "Soenting Melajoe"
    assert scraper._pdf_title_for(item) == "Soenting Melajoe — No. 2 (9/1/1914)"

    assert scraper._publisher_for({"kind": "koran", "title": ""}) == scraper.PUBLISHER


def test_normalize_item_preserves_source_schema() -> None:
    row = scraper._normalize_item(
        "majalah", {"id": "1", "title": "Api Kartini", "year": "1959", "number": "1"}
    )


def test_fetch_collection_uses_complete_json_array(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_get(url: str, **kwargs: Any) -> list[dict[str, str]]:
        calls.append((url, kwargs))
        return [{"id": "7", "title": "A book", "year": "2000", "author": "A"}]

    monkeypatch.setattr(scraper, "http_get_json", fake_get)
    rows = scraper.fetch_collection("buku", timeout_s=12, retries=1, backoff_s=0.25)

    assert rows[0]["kind"] == "buku"
    assert rows[0]["preview_url"].endswith("/api/preview/buku/7")
    assert calls == [
        (
            "https://perempuan.logosid.app/api/buku",
            {"timeout_s": 12, "retries": 1, "backoff_s": 0.25, "insecure_ssl": False},
        )
    ]


def test_scrape_collections_limits_each_collection_independently(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_rows = {
        "majalah": [{"id": "1"}, {"id": "2"}],
        "buku": [{"id": "3"}, {"id": "4"}],
    }

    def fake_fetch(kind: str, **_kwargs: Any) -> list[dict[str, Any]]:
        return [scraper._normalize_item(kind, item) for item in source_rows[kind]]

    monkeypatch.setattr(scraper, "fetch_collection", fake_fetch)
    monkeypatch.setattr(scraper.time, "sleep", lambda _seconds: None)
    meta, rows = scraper.scrape_collections(
        kinds=("majalah", "buku"), limit=1, sleep_s=0.1
    )

    assert meta["counts"] == {"majalah": 2, "buku": 2}
    assert meta["total"] == 2
    assert [(row["kind"], row["id"]) for row in rows] == [
        ("majalah", "1"),
        ("buku", "3"),
    ]


def test_pdf_filename_includes_kind_and_id() -> None:
    first = {"kind": "buku", "id": "1", "title": "Same title"}
    second = {"kind": "majalah", "id": "1", "title": "Same title"}
    assert scraper._pdf_filename(first) == "buku-1-same-title.pdf"
    assert scraper._pdf_filename(first) != scraper._pdf_filename(second)


def test_download_single_streams_and_embeds_metadata(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    item = scraper._normalize_item(
        "buku", {"id": "1", "title": "A book", "year": "2000", "author": "An Author"}
    )
    downloaded: dict[str, Any] = {}
    embedded: dict[str, Any] = {}

    def fake_download(url: str, dest: str, **kwargs: Any) -> str:
        downloaded.update(url=url, dest=dest, kwargs=kwargs)
        Path(dest).write_bytes(b"%PDF-test")
        return "pdf"

    def fake_embed(path: str, **kwargs: Any) -> None:
        embedded.update(path=path, kwargs=kwargs)

    monkeypatch.setattr(scraper, "download_to_path", fake_download)
    monkeypatch.setattr(scraper, "embed_pdf_metadata", fake_embed)
    record = scraper.download_single(
        item,
        files_dir=str(tmp_path),
        timeout_s=20,
        retries=2,
        backoff_s=0.5,
        insecure_ssl=False,
        embed_metadata=True,
        embed_backup=True,
    )

    assert record.status is Status.DOWNLOADED
    assert record.file_path == str(tmp_path / "buku-1-a-book.pdf")
    assert downloaded["url"] == item["preview_url"]
    assert embedded["path"] == record.file_path
    assert embedded["kwargs"]["title"] == "A book"
    assert embedded["kwargs"]["author"] == "An Author"
    assert embedded["kwargs"]["publisher"] == scraper.PUBLISHER
    assert embedded["kwargs"]["publication_date"] == "2000"


def test_write_outputs_keeps_json_and_csv_metadata(tmp_path: Path) -> None:
    item = scraper._normalize_item(
        "majalah", {"id": "1", "title": "Api Kartini", "year": "1959"}
    )
    scraper.write_outputs(
        out_dir=str(tmp_path), meta={"total": 1}, books=[item]
    )

    payload = json.loads((tmp_path / "books.json").read_text(encoding="utf-8"))
    assert payload["books"][0]["kind"] == "majalah"
    with (tmp_path / "books.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["kind"] == "majalah"
    assert rows[0]["source_url"].endswith("/baca/majalah/1")
