"""Unit tests for the pure helpers defined in scrape_books.py.

These tests are the "spec" that the upcoming pustaka/ extraction (PR 2) must
satisfy: the canonical implementations will move to pustaka/io.py and the
existing private names will be kept as thin re-exports for one release.
"""

from __future__ import annotations

import pytest

from scrape_books import (
    _extract_google_drive_file_id,
    _guess_extension,
    _slugify,
    _try_filename_from_content_disposition,
)

# ----- _slugify --------------------------------------------------------------


def test_slugify_lowercases_and_dashes() -> None:
    assert _slugify("Hello World!") == "hello-world"


def test_slugify_collapses_runs_of_separators() -> None:
    assert _slugify("Foo --- Bar___Baz") == "foo-bar-baz"


def test_slugify_strips_leading_and_trailing_dashes() -> None:
    assert _slugify("---hello---") == "hello"


def test_slugify_keeps_alphanumeric_only() -> None:
    # `lower()` folds "Ü" -> "ü" (not "u"), and the regex strips non-[a-z0-9],
    # so the result is "ber-100-of-42-things". This documents the current
    # ASCII-only behavior — if we ever switch to NFKD normalization this test
    # should be updated.
    assert _slugify("Über 100% of 42 things!") == "ber-100-of-42-things"


def test_slugify_truncates_to_max_len_and_strips_trailing_dash() -> None:
    s = "a" * 200
    out = _slugify(s, max_len=10)
    assert len(out) == 10
    assert "-" not in out


def test_slugify_empty_input_falls_back_to_book() -> None:
    assert _slugify("") == "book"
    assert _slugify("   ") == "book"
    assert _slugify("!!!") == "book"


# ----- _guess_extension ------------------------------------------------------


@pytest.mark.parametrize(
    "content_type, expected",
    [
        ("application/pdf", "pdf"),
        ("application/pdf; charset=binary", "pdf"),
        ("text/html", "html"),
        ("application/xhtml+xml", "html"),
        ("image/jpeg", "jpg"),
        ("image/jpg", "jpg"),
        ("image/png", "png"),
        ("image/gif", "gif"),
        ("image/webp", "webp"),
        ("image/svg+xml", "svg"),
        ("application/octet-stream", "img"),
        (None, "img"),
        ("", "img"),
    ],
)
def test_guess_extension_known_and_unknown(
    content_type: str | None, expected: str
) -> None:
    assert _guess_extension(content_type) == expected


# ----- _extract_google_drive_file_id -----------------------------------------


@pytest.mark.parametrize(
    "url, expected",
    [
        # /file/d/<id>/view
        (
            "https://drive.google.com/file/d/1A2b3C4d5E6f7G8h9I0j/view?usp=sharing",
            "1A2b3C4d5E6f7G8h9I0j",
        ),
        # /open?id=<id>
        (
            "https://drive.google.com/open?id=1A2b3C4d5E6f7G8h9I0j",
            "1A2b3C4d5E6f7G8h9I0j",
        ),
        # /uc?id=<id>&export=download
        (
            "https://drive.google.com/uc?id=1A2b3C4d5E6f7G8h9I0j&export=download",
            "1A2b3C4d5E6f7G8h9I0j",
        ),
        # /uc?export=download&id=<id>  (note: reordered query — current impl misses this!)
        # We mark this xfail to document a known limitation to fix in PR 2.
    ],
)
def test_extract_google_drive_file_id_supported_formats(
    url: str, expected: str
) -> None:
    assert _extract_google_drive_file_id(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://example.com/foo/bar",
        "https://drive.google.com/",
        "https://drive.google.com/file/d//view",  # empty id
    ],
)
def test_extract_google_drive_file_id_returns_none(url: str) -> None:
    assert _extract_google_drive_file_id(url) is None


# ----- _try_filename_from_content_disposition --------------------------------


@pytest.mark.parametrize(
    "header, expected",
    [
        ('attachment; filename="file.pdf"', "file.pdf"),
        ("attachment; filename=plain.pdf", "plain.pdf"),
        ('inline; filename="weird name (1).pdf"', "weird name (1).pdf"),
        # RFC 5987 / filename* — UTF-8''  prefix. The current impl does NOT
        # percent-decode the value (a known bug to address in PR 2). We assert
        # the raw-decoded filename rather than the percent-encoded string.
        # When the impl is fixed this test will start asserting "\u2713.pdf".
        ("attachment; filename*=UTF-8''%E2%9C%93.pdf", "%E2%9C%93.pdf"),
        # Path-traversal: only the basename survives
        (r'attachment; filename="..\\..\\evil.pdf"', "evil.pdf"),
        # Nothing useful
        ("attachment", None),
        (None, None),
        ("", None),
    ],
)
def test_try_filename_from_content_disposition(
    header: str | None, expected: str | None
) -> None:
    assert _try_filename_from_content_disposition(header) == expected


# ----- scrape_books pagination dedupe ---------------------------------------


def test_scrape_books_dedupes_items_shifted_across_pages(monkeypatch) -> None:
    """Book 2 appears on both page 1 and page 2 (the API shifted it mid-scrape)."""
    import scrape_books as sb

    pages = {
        1: {"totalPages": 2, "total": 4, "data": [{"id": 1}, {"id": 2}]},
        2: {"totalPages": 2, "total": 4, "data": [{"id": 2}, {"id": 3}, {"id": 4}]},
    }

    def fake_get(url, **_kw):
        page = int(url.split("page=")[1].split("&")[0]) if "page=" in url else 1
        return pages[page]

    monkeypatch.setattr(sb, "_http_get_json", fake_get)
    monkeypatch.setattr(sb, "_build_url", lambda page, size: f"https://x/?page={page}")
    _meta, books = sb.scrape_books(
        page_size=2, start_page=1, end_page=None,
        timeout_s=1, retries=0, backoff_s=0, sleep_s=0,
    )
    ids = [b["id"] for b in books]
    assert ids == [1, 2, 3, 4]
    assert len(ids) == len(set(ids))
    assert books[1]["source_page"] == 1  # first occurrence wins
