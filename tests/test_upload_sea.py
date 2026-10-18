"""Tests for upload_sea: path parsing and page-ground-truth verification.

The verifier regression these pin down cost 38 duplicate book records on
2026-10-19: ``check()``'s ``results[]`` is a fuzzy top-10, so it reports
``exact_match=False`` for books that were uploaded moments earlier. Both the
pre-fix and post-fix verifiers called those uploads UNVERIFIED, the next
pass treated them as new, and masasilam landed twice.
"""

from __future__ import annotations

from typing import cast
import requests
from upload_sea import _MIME, book_has_format, sanitize_filename, upload_book_id, verify


class FakeResp:
    def __init__(self, status_code: int = 200, text: str = "") -> None:
        self.status_code = status_code
        self.text = text


class FakeSession:
    """Serves a canned book page regardless of path (enough for these tests)."""

    def __init__(self, text: str, status_code: int = 200) -> None:
        self._text = text
        self._status = status_code
        self.requested: list[str] = []

    def get(self, url: str, timeout: int = 0) -> FakeResp:
        self.requested.append(url)
        return FakeResp(self._status, self._text)


def session(stub: FakeSession) -> "requests.Session":
    """Hand the duck-typed stub to an API annotated as taking a Session.

    The stub implements only ``get()``; ``cast`` says so explicitly instead
    of widening the real signatures to accept anything.
    """
    return cast("requests.Session", stub)


PAGE = """
<a href="/read/7609/epub">EPUB</a>
<a href="/read/7609/pdf">PDF</a>
<a href="/read/7610/epub">EPUB</a>
"""


def test_upload_book_id_parses_location() -> None:
    assert upload_book_id("/book/7609/") == 7609


def test_upload_book_id_rejects_bounced_locations() -> None:
    assert upload_book_id("/") is None
    assert upload_book_id("") is None
    assert upload_book_id("/login") is None


def test_book_has_format_is_scoped_to_that_record() -> None:
    s = session(FakeSession(PAGE))
    assert book_has_format(s, 7609, "pdf") is True
    assert book_has_format(s, 7610, "pdf") is False


def test_book_has_format_false_for_unknown_record() -> None:
    s = session(FakeSession(""))
    assert book_has_format(s, 7609, "epub") is False


def test_book_has_format_false_on_http_error() -> None:
    s = session(FakeSession(PAGE, status_code=500))
    assert book_has_format(s, 7609, "epub") is False


def test_verify_uses_page_not_check_api_when_book_id_given() -> None:
    s = session(FakeSession(PAGE))
    # title/author are deliberately wrong: with a book_id the verifier reads
    # formats off /book/<id>/ and never consults the check API.
    assert verify(s, title="anything", fmt="epub", book_id=7609) is True
    assert verify(s, title="anything", fmt="epub", book_id=999999) is False


def test_book_has_format_matches_the_emitted_form_exactly() -> None:
    """calibre-web emits lowercase extensions, and we match them as-is.

    Case-insensitivity here would be untested generosity: the page only ever
    serves lowercase, so there is no uppercase variant to be lenient about.
    """
    s = session(FakeSession('<a href="/read/7609/epub">x</a>'))
    assert book_has_format(s, 7609, "epub") is True
    assert book_has_format(s, 7609, "pdf") is False


def test_mime_covers_both_formats_langka_uploads() -> None:
    """langka produces PDFs; the uploader must send the right Content-Type.

    A wrong or missing MIME makes calibre-web mis-detect the format on
    upload, which then breaks format-aware dedupe: a PDF that lands as an
    EPUB gets re-uploaded on every later pass.
    """
    assert _MIME[".pdf"] == "application/pdf"
    assert _MIME[".epub"] == "application/epub+zip"


def test_sanitize_filename_preserves_pdf_extension() -> None:
    """calibre-web picks the format from the uploaded filename extension.

    If sanitize_filename() dropped or mangled the .pdf suffix the file would
    land without a recognized format and could never dedupe.
    """
    assert sanitize_filename(
        "486-uranium-indonesia-dalam-zaman-atoom.pdf"
    ).endswith(".pdf")
    assert (
        sanitize_filename("188-tesis-45-tahun-pki.pdf")
        == "188-tesis-45-tahun-pki.pdf"
    )
