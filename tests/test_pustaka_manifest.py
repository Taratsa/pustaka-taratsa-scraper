"""Unit tests for pustaka/manifest.py."""

from __future__ import annotations

import csv
import json
import os

import pytest

from pustaka.manifest import BookRecord, Status, write_manifest


def test_bookrecord_to_dict_minimal() -> None:
    r = BookRecord(slug="a", status=Status.DOWNLOADED)
    d = r.to_dict()
    assert d["slug"] == "a"
    assert d["status"] == "downloaded"
    # No error key when there's no error.
    assert "error" not in d


def test_bookrecord_to_dict_includes_error() -> None:
    r = BookRecord(slug="a", status=Status.FAILED, error="boom")
    d = r.to_dict()
    assert d["error"] == "boom"


def test_bookrecord_extra_fields_are_merged() -> None:
    r = BookRecord(
        slug="a", status=Status.SKIPPED, extra={"year": "1999", "subject": "x"}
    )
    d = r.to_dict()
    assert d["year"] == "1999"
    assert d["subject"] == "x"


def test_write_manifest_creates_both_files(tmp_path) -> None:
    out = tmp_path / "m"
    recs = [
        BookRecord(
            slug="s1",
            title="T1",
            author="A1",
            status=Status.DOWNLOADED,
            file_path=str(out / "s1.pdf"),
            source_url="https://x/1",
            extra={"year": "1999", "tags": ["a", "b"]},
        ),
        BookRecord(
            slug="s2",
            title="T2",
            author="A2",
            status=Status.FAILED,
            error="404",
        ),
    ]
    write_manifest(recs, out_dir=str(out))
    assert (out / "books_manifest.json").exists()
    assert (out / "books_manifest.csv").exists()

    j = json.loads((out / "books_manifest.json").read_text())
    assert len(j) == 2
    assert j[0]["tags"] == ["a", "b"]

    with open(out / "books_manifest.csv") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2
    # tags is pipe-joined in CSV
    assert rows[0]["tags"] == "a|b"
    # The failed record has its error column populated
    assert rows[1]["error"] == "404"


def test_write_manifest_with_custom_filenames(tmp_path) -> None:
    out = tmp_path / "m"
    recs = [BookRecord(slug="s1", status=Status.DOWNLOADED)]
    write_manifest(
        recs,
        out_dir=str(out),
        json_name="docs_manifest.json",
        csv_name="docs_manifest.csv",
    )
    assert (out / "docs_manifest.json").exists()
    assert (out / "docs_manifest.csv").exists()
