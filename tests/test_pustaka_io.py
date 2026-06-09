"""Unit tests for pustaka/io.py."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List

import pytest

from pustaka.io import (
    extract_google_drive_file_id,
    guess_extension,
    slugify,
    stable_field_order,
    try_filename_from_content_disposition,
    write_csv,
    write_json,
)

# ----- slugify ---------------------------------------------------------------


def test_slugify_strips_and_dashes() -> None:
    assert slugify("  Hello, World! ") == "hello-world"


def test_slugify_truncates_without_dangling_dash() -> None:
    out = slugify("a" * 200, max_len=10)
    assert out == "a" * 10


def test_slugify_empty_falls_back_to_book() -> None:
    assert slugify("") == "book"


# ----- guess_extension -------------------------------------------------------


@pytest.mark.parametrize(
    "ct, ext",
    [
        ("application/pdf", "pdf"),
        ("image/jpeg", "jpg"),
        ("image/svg+xml", "svg"),
        ("text/html; charset=utf-8", "html"),
        (None, "img"),
        ("", "img"),
        ("application/octet-stream", "img"),
    ],
)
def test_guess_extension(ct, ext) -> None:
    assert guess_extension(ct) == ext


# ----- extract_google_drive_file_id ------------------------------------------


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://drive.google.com/file/d/ABC123/view?usp=sharing", "ABC123"),
        ("https://drive.google.com/open?id=ABC123", "ABC123"),
        ("https://drive.google.com/uc?id=ABC123&export=download", "ABC123"),
        ("https://example.com/foo", None),
        ("", None),
    ],
)
def test_extract_google_drive_file_id(url, expected) -> None:
    assert extract_google_drive_file_id(url) == expected


# ----- try_filename_from_content_disposition --------------------------------


def test_filename_quoted() -> None:
    assert (
        try_filename_from_content_disposition('attachment; filename="book.pdf"')
        == "book.pdf"
    )


def test_filename_unquoted() -> None:
    assert (
        try_filename_from_content_disposition("attachment; filename=book.pdf")
        == "book.pdf"
    )


def test_filename_strips_path_traversal() -> None:
    assert (
        try_filename_from_content_disposition(
            r'attachment; filename="..\\..\\evil.pdf"'
        )
        == "evil.pdf"
    )


def test_filename_none_when_absent() -> None:
    assert try_filename_from_content_disposition(None) is None
    assert try_filename_from_content_disposition("attachment") is None


# ----- write_json / write_csv / stable_field_order --------------------------


def test_write_json_creates_parent_dirs(tmp_path) -> None:
    p = tmp_path / "nested" / "out.json"
    write_json(str(p), {"a": 1})
    assert json.loads(p.read_text()) == {"a": 1}


def test_write_csv_stable_field_order(tmp_path) -> None:
    p = tmp_path / "out.csv"
    rows: List[Dict[str, Any]] = [
        {"title": "T1", "slug": "s1", "author": "A1", "status": "ok"},
        {"title": "T2", "slug": "s2", "author": "A2", "status": "ok"},
    ]
    fields = stable_field_order(rows, preferred=["slug", "title"])
    write_csv(str(p), rows, fieldnames=fields)
    lines = p.read_text().splitlines()
    # Header line must have slug, title first (the preferred set, intersected).
    header = lines[0]
    assert header.startswith("slug,title")
    # All rows must be present.
    assert len(lines) == 1 + len(rows)


def test_write_csv_ignores_extras(tmp_path) -> None:
    p = tmp_path / "out.csv"
    rows = [{"a": 1, "b": 2, "extra": 99}]
    write_csv(str(p), rows, fieldnames=["a", "b"])
    text = p.read_text()
    assert "extra" not in text
    assert "a,b" in text


# ----- stable_field_order ----------------------------------------------------


def test_stable_field_order_intersects_preferred() -> None:
    rows = [{"a": 1, "b": 2, "c": 3}]
    order = stable_field_order(rows, preferred=["c", "missing", "a"])
    assert order[0] == "c"
    assert "a" in order
    assert "b" in order
    # Missing keys are not inserted.
    assert "missing" not in order
