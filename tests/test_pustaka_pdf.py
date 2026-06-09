"""Tests for pustaka/pdf.py — the promoted home of pdf_metadata_embed.

Most of the round-trip coverage still lives in
``tests/test_pdf_metadata_embed.py`` (which now hits the shim). This file
focuses on the *behavioural* fixes that landed in PR 4:

- The silent XMP-write ``except Exception: pass`` now logs a warning.
- ``_date_to_pdf_prefix`` accepts YYYY, YYYY-MM, YYYY-MM-DD (and rejects
  other shapes cleanly).
- The module-level ``re`` import replaces the inlined ``import re as _re``
  shenanigans.
"""

from __future__ import annotations

import io
import logging

import pytest

from pustaka.pdf import (
    PdfMetadataError,
    _date_to_pdf_prefix,
    build_xmp_packet,
    embed_pdf_metadata,
    load_pypdf,
)


def _make_minimal_pdf() -> bytes:
    """Build a one-page PDF in memory via pypdf's writer."""
    _, PdfWriter = load_pypdf()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


@pytest.fixture
def sample_pdf(tmp_path) -> str:
    data = _make_minimal_pdf()
    p = tmp_path / "sample.pdf"
    p.write_bytes(data)
    return str(p)


# ----- _date_to_pdf_prefix ---------------------------------------------------


@pytest.mark.parametrize(
    "value,expected",
    [
        ("2020", "D:2020"),
        ("2020-01", "D:202001"),
        ("2020-01-02", "D:20200102"),
        ("  2020-01-02  ", "D:20200102"),
    ],
)
def test_date_to_pdf_prefix_valid(value: str, expected: str) -> None:
    assert _date_to_pdf_prefix(value) == expected


@pytest.mark.parametrize("value", ["", "   ", "not-a-date", "20-01-02", "2020/01/02"])
def test_date_to_pdf_prefix_invalid(value: str) -> None:
    assert _date_to_pdf_prefix(value) is None


# ----- build_xmp_packet: structural sanity -----------------------------------


def test_build_xmp_packet_starts_with_xpacket_pi() -> None:
    out = build_xmp_packet(title="T", author="A", subject="S", keywords="K")
    assert out.startswith(b"<?xpacket begin=")
    assert b"<?xpacket end='w'?>" in out


def test_build_xmp_packet_well_formed_xml() -> None:
    """Every public build should be parseable as XML."""
    import xml.etree.ElementTree as ET

    out = build_xmp_packet(
        title="T & Co",
        author="A <B>",
        subject="S",
        keywords="K1, K2",
        publisher="P",
        creation_date="2020-01-02",
    )
    # Should not raise.
    ET.fromstring(out.split(b"?>", 1)[1].rsplit(b"<?xpacket", 1)[0])


def test_build_xmp_packet_omits_empty_optional_blocks() -> None:
    out = build_xmp_packet(title="T", author="A", subject="S", keywords="K")
    # publisher + date are empty -> their blocks must not appear at all.
    assert b"dc:publisher" not in out
    assert b"dc:date" not in out


def test_build_xmp_packet_includes_publisher_and_date_when_set() -> None:
    out = build_xmp_packet(
        title="T",
        author="A",
        subject="S",
        keywords="K",
        publisher="Press",
        creation_date="2020-01-02",
    )
    assert b"<dc:publisher>" in out
    assert b"Press" in out
    assert b"<dc:date>" in out
    assert b"2020-01-02" in out


# ----- silent XMP-swallow regression -----------------------------------------


def test_embed_pdf_metadata_logs_warning_on_xmp_failure(
    sample_pdf: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If pypdf rejects the XMP stream construction, we must log, not pass."""
    import pypdf.generic as pg

    # Make the DecodedStreamObject constructor blow up to force the except
    # branch inside _attach_xmp_packet.
    class _Boom:
        def __init__(self, *a, **kw):
            raise RuntimeError("simulated XMP failure")

    monkeypatch.setattr(pg, "DecodedStreamObject", _Boom)

    # We need at least one metadata field so the function actually does work.
    with caplog.at_level(logging.WARNING, logger="pustaka.pdf"):
        embed_pdf_metadata(
            sample_pdf, title="T", author="A", write_xmp=True, backup=False
        )

    # The Info-dict write must have happened (the file is still valid),
    # and a warning must have been logged about the XMP failure.
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert any("XMP" in r.getMessage() for r in warnings), (
        "expected a WARNING about XMP write failure; got: "
        + repr([r.getMessage() for r in caplog.records])
    )

    # And the Info dict was still written — title is recoverable.
    from pypdf import PdfReader

    r = PdfReader(sample_pdf)
    assert r.metadata.title == "T"


# ----- field-semantics comment is present in the module ----------------------


def test_pdf_module_docstring_explains_date_vs_creationdate() -> None:
    """Module docstring must call out the /Date vs /CreationDate distinction."""
    import pustaka.pdf as mod

    assert "/Date" in (mod.__doc__ or "")
    assert "/CreationDate" in (mod.__doc__ or "")
    assert "publication" in (mod.__doc__ or "").lower()


# ----- no inlined re import inside embed_pdf_metadata ------------------------


def test_no_inline_re_import_in_embed_pdf_metadata() -> None:
    """PR 4 fix: the ``import re as _re`` / ``_re2`` pattern was removed."""
    import inspect

    from pustaka.pdf import embed_pdf_metadata

    src = inspect.getsource(embed_pdf_metadata)
    assert "import re as" not in src
    assert "_re2" not in src


# ----- compatibility shim ----------------------------------------------------


def test_legacy_shim_re_exports_same_symbols() -> None:
    """The shim pdf_metadata_embed.py must keep exporting the public API."""
    import pdf_metadata_embed as legacy
    import pustaka.pdf as new

    for name in (
        "load_pypdf",
        "build_xmp_packet",
        "embed_pdf_metadata",
        "PdfMetadataError",
    ):
        assert getattr(legacy, name) is getattr(new, name)
