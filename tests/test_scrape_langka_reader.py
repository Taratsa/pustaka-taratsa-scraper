"""Focused tests for the Langka Logos browser reader downloader."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from scrape_langka_reader import (
    DownloadError,
    ReaderPage,
    download_pdf,
    parse_content_range,
    parse_item_id,
)

SAMPLE_PDF = b"%PDF-1.5\n" + bytes(range(256)) * 3  # 773 bytes


class FakeReader:
    """Serves SAMPLE_PDF ranges the way /i/<ID>/pdf does."""

    def __init__(self, payload: bytes = SAMPLE_PDF):
        self.payload = payload
        self.item_id = "LGK-28200"
        self.requests: list[tuple[int, int]] = []

    def fetch_range(self, begin: int, end: int) -> tuple[bytes, int]:
        self.requests.append((begin, end))
        end = min(end, len(self.payload) - 1)
        return self.payload[begin : end + 1], len(self.payload)


class FakeEvalCDP:
    def __init__(self, payload: dict):
        self.payload = payload
        self.calls: list[tuple[str, dict, str | None]] = []

    def call(self, method, params=None, session_id=None):
        self.calls.append((method, params or {}, session_id))
        if method != "Runtime.evaluate":
            raise AssertionError(f"unexpected CDP call: {method}")
        return {"result": {"value": json.dumps(self.payload)}}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("LGK-28200", "LGK-28200"),
        ("  LGK-28200  ", "LGK-28200"),
        ("https://langka.logosid.app/i/LGK-28200/baca", "LGK-28200"),
        ("/i/LGK-28200", "LGK-28200"),
        ("https://langka.logosid.app/i/LGK-28200", "LGK-28200"),
        ("WB-00087", "WB-00087"),
    ],
)
def test_parse_item_id_accepts_ids_and_urls(value: str, expected: str) -> None:
    assert parse_item_id(value) == expected


@pytest.mark.parametrize("value", ["", "   ", "https://langka.logosid.app/", "LGK 28200", "/i/"])
def test_parse_item_id_rejects_other_input(value: str) -> None:
    with pytest.raises(ValueError):
        parse_item_id(value)


def test_parse_content_range() -> None:
    assert parse_content_range("bytes 0-1023/15195090") == (0, 1023, 15195090)
    assert parse_content_range(" bytes 512-1023/1024 ") == (512, 1023, 1024)


@pytest.mark.parametrize("header", [None, "", "bytes */15195090", "items 0-1/2"])
def test_parse_content_range_rejects_malformed(header: str | None) -> None:
    with pytest.raises(DownloadError):
        parse_content_range(header)


def test_reader_fetch_range_sends_reader_header_and_decodes() -> None:
    chunk = SAMPLE_PDF[0:16]
    cdp = FakeEvalCDP(
        {
            "status": 206,
            "contentRange": f"bytes 0-15/{len(SAMPLE_PDF)}",
            "b64": base64.b64encode(chunk).decode("ascii"),
        }
    )
    reader = ReaderPage.__new__(ReaderPage)
    reader.item_id = "LGK-28200"
    reader.cdp = cdp
    reader.session_id = "session-1"

    data, total = reader.fetch_range(0, 15)

    assert data == chunk
    assert total == len(SAMPLE_PDF)
    method, params, session_id = cdp.calls[0]
    assert method == "Runtime.evaluate"
    assert session_id == "session-1"
    expression = params["expression"]
    assert "/i/LGK-28200/pdf" in expression
    assert "x-ls-reader" in expression
    assert "bytes=0-15" in expression
    assert params["awaitPromise"] is True


def test_reader_fetch_range_surfaces_http_error_text() -> None:
    cdp = FakeEvalCDP(
        {"status": 403, "text": "Pindaian hanya bisa dibaca di halaman baca."}
    )
    reader = ReaderPage.__new__(ReaderPage)
    reader.item_id = "LGK-28200"
    reader.cdp = cdp
    reader.session_id = "session-1"

    with pytest.raises(DownloadError, match="HTTP 403.*halaman baca"):
        reader.fetch_range(0, 15)


def test_reader_fetch_range_rejects_shifted_content_range() -> None:
    cdp = FakeEvalCDP(
        {
            "status": 206,
            "contentRange": f"bytes 8-23/{len(SAMPLE_PDF)}",
            "b64": base64.b64encode(SAMPLE_PDF[8:24]).decode("ascii"),
        }
    )
    reader = ReaderPage.__new__(ReaderPage)
    reader.item_id = "LGK-28200"
    reader.cdp = cdp
    reader.session_id = "session-1"

    with pytest.raises(DownloadError, match="asked bytes 0-15, got 8-23"):
        reader.fetch_range(0, 15)


def test_download_pdf_reassembles_ranges(tmp_path: Path) -> None:
    reader = FakeReader()
    dest = tmp_path / "LGK-28200.pdf"

    saved = download_pdf(reader, dest, chunk_size=100)

    assert saved == dest
    assert dest.read_bytes() == SAMPLE_PDF
    assert not (tmp_path / "LGK-28200.pdf.part").exists()
    # probe 0-0, then 100-byte ranges
    assert reader.requests[0] == (0, 0)
    assert reader.requests[1] == (0, 99)
    assert reader.requests[-1][1] == len(SAMPLE_PDF) - 1


def test_download_pdf_resumes_existing_part(tmp_path: Path) -> None:
    reader = FakeReader()
    dest = tmp_path / "LGK-28200.pdf"
    part = tmp_path / "LGK-28200.pdf.part"
    part.write_bytes(SAMPLE_PDF[:300])

    download_pdf(reader, dest, chunk_size=200)

    assert dest.read_bytes() == SAMPLE_PDF
    assert not part.exists()
    # everything after the probe starts at or past the resumed offset
    assert reader.requests[0] == (0, 0)
    assert reader.requests[1] == (300, 499)


def test_download_pdf_discards_oversized_part(tmp_path: Path) -> None:
    reader = FakeReader()
    dest = tmp_path / "LGK-28200.pdf"
    part = tmp_path / "LGK-28200.pdf.part"
    part.write_bytes(b"x" * (len(SAMPLE_PDF) + 50))

    download_pdf(reader, dest, chunk_size=1000)

    assert dest.read_bytes() == SAMPLE_PDF
    assert reader.requests[1] == (0, len(SAMPLE_PDF) - 1)


def test_download_pdf_rejects_non_pdf(tmp_path: Path) -> None:
    reader = FakeReader(b"<html>login</html>")
    dest = tmp_path / "LGK-28200.pdf"

    with pytest.raises(DownloadError, match="not a PDF"):
        download_pdf(reader, dest, chunk_size=100)

    assert not dest.exists()
    assert not (tmp_path / "LGK-28200.pdf.part").exists()


def test_download_pdf_fails_when_total_changes(tmp_path: Path) -> None:
    class ChangingReader(FakeReader):
        def fetch_range(self, begin: int, end: int) -> tuple[bytes, int]:
            data, total = super().fetch_range(begin, end)
            return data, total + (1 if begin else 0)

    reader = ChangingReader()
    dest = tmp_path / "LGK-28200.pdf"

    with pytest.raises(DownloadError, match="total changed"):
        download_pdf(reader, dest, chunk_size=100)

    assert not dest.exists()
