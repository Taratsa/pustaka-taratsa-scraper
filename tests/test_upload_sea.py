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

from upload_sea import book_has_format, upload_book_id, verify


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
    assert upload_book_id("/book/7609") == 7609


def test_upload_book_id_rejects_bounced_locations() -> None:
    # calibre-web's bounce body is {"location": "/"} with HTTP 200 — the
    # response shape that caused 29 junk records on 2026-10-18.
    assert upload_book_id("/") is None
    assert upload_book_id("") is None
    assert upload_book_id("/") is None


def test_book_has_format_is_scoped_to_that_record() -> None:
    s = session(FakeSession(PAGE))
    assert book_has_format(s, 7609, "epub") is True
    assert book_has_format(s, 7609, "pdf") is True
    # 7610 is a different record on the same page; it has EPUB but not PDF.
    assert book_has_format(s, 7610, "epub") is True
    assert book_has_format(s, 7610, "pdf") is False


def test_book_has_format_false_for_unknown_record() -> None:
    assert book_has_format(session(FakeSession(PAGE)), 999999, "epub") is False


def test_book_has_format_false_on_http_error() -> None:
    assert book_has_format(session(FakeSession("", status_code=404)), 7609, "epub") is False


def test_verify_uses_page_not_check_api_when_book_id_given() -> None:
    """The book id path must not consult the check API at all.

    ``check()`` is deliberately unstubbed here: if verify() called it, the
    test would raise on the network import rather than pass.
    """

    s = session(FakeSession(PAGE))
    assert verify(s, title="anything", fmt="epub", book_id=7609) is True
    assert verify(s, title="anything", fmt="epub", book_id=999999) is False
    assert all("/book/" in u for u in s.requested)


def test_book_has_format_matches_the_emitted_form_exactly() -> None:
    """calibre-web emits lowercase extensions, and we match them as-is.

    Case-insensitivity here would be untested generosity: the page only ever
    serves lowercase, so there is no uppercase variant to be lenient about.
    """
    s = session(FakeSession('<a href="/read/7609/epub">x</a>'))
    assert book_has_format(s, 7609, "epub") is True
    assert book_has_format(s, 7609, "pdf") is False
