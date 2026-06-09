"""Unit tests for the pure helpers in pdf_metadata_embed.py.

We test:
- build_xmp_packet: XML is well-formed, escapes special characters,
  includes/excludes optional blocks (publisher, DC:date) correctly.
- embed_pdf_metadata: round-trip — write metadata, read it back via pypdf,
  assert title/author/subject/keywords/publisher are all present and that
  the XMP packet survives in the output file.
"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET

import pytest

from pdf_metadata_embed import build_xmp_packet, embed_pdf_metadata, load_pypdf

# ----- build_xmp_packet ------------------------------------------------------


def test_build_xmp_packet_basic_shape() -> None:
    packet = build_xmp_packet(
        title="Hello",
        author="Alice",
        subject="A subject",
        keywords="a, b, c",
    )
    # Must be valid XML
    ET.fromstring(packet)
    text = packet.decode("utf-8")
    assert "<?xpacket begin" in text
    assert "<?xpacket end='w'?>" in text
    assert "<dc:title>" in text
    assert "Hello" in text
    assert "Alice" in text
    assert "A subject" in text
    assert "a, b, c" in text


def test_build_xmp_packet_escapes_special_chars() -> None:
    packet = build_xmp_packet(
        title='A & B <c> "d"',
        author="O'Reilly",
        subject="",
        keywords="<weird>&'\"",
    )
    # XML must still parse — the whole point of escaping.
    root = ET.fromstring(packet)

    # Walk the parsed tree and collect every text/attribute value. Escapes
    # are invisible to the parsed DOM, so the literal characters must be
    # present somewhere as the *value* of an element/attribute.
    def all_text(elem: ET.Element) -> list[str]:
        out = [elem.text or "", elem.tail or ""]
        for k, v in elem.attrib.items():
            out.append(v)
        for child in elem:
            out.extend(all_text(child))
        return out

    blob = "\n".join(all_text(root))
    assert "A & B" in blob
    assert "<c>" in blob
    assert '"d"' in blob
    # Raw bytes must contain the escaped form, not the raw '<c>'.
    raw = packet.decode("utf-8")
    assert "&amp;" in raw
    assert "&lt;c&gt;" in raw


def test_build_xmp_packet_omits_publisher_block_when_blank() -> None:
    packet = build_xmp_packet(
        title="T", author="A", subject="", keywords="", publisher=""
    )
    text = packet.decode("utf-8")
    assert "<dc:publisher>" not in text


def test_build_xmp_packet_includes_publisher_block_when_set() -> None:
    packet = build_xmp_packet(
        title="T", author="A", subject="", keywords="", publisher="Kacabenggala"
    )
    text = packet.decode("utf-8")
    assert "<dc:publisher>" in text
    assert "Kacabenggala" in text


def test_build_xmp_packet_omits_date_block_when_blank() -> None:
    packet = build_xmp_packet(
        title="T", author="A", subject="", keywords="", creation_date=""
    )
    text = packet.decode("utf-8")
    assert "<DC:date>" not in text
    assert "<dc:date>" not in text


def test_build_xmp_packet_includes_date_block_when_set() -> None:
    packet = build_xmp_packet(
        title="T", author="A", subject="", keywords="", creation_date="2020-05-12"
    )
    text = packet.decode("utf-8")
    # XML is case-sensitive; the canonical Dublin Core element is dc:date.
    assert "<dc:date>" in text
    assert "2020-05-12" in text


# ----- embed_pdf_metadata round-trip -----------------------------------------


def _make_minimal_pdf() -> bytes:
    """Build a one-page PDF in memory via pypdf's writer.

    We import lazily so the test can skip gracefully if pypdf isn't available.
    """
    PdfReader, PdfWriter = load_pypdf()
    # We don't need to read an existing file; build from scratch.
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    import io

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


@pytest.fixture
def sample_pdf(tmp_path):
    PdfReader, _ = load_pypdf()
    data = _make_minimal_pdf()
    p = tmp_path / "sample.pdf"
    p.write_bytes(data)
    return str(p)


def test_embed_pdf_metadata_writes_info_dict(sample_pdf: str) -> None:
    embed_pdf_metadata(
        sample_pdf,
        title="T",
        author="A",
        subject="S",
        keywords="k1, k2",
        publisher="P",
        publication_date="2020-05-12",
        write_xmp=False,
    )
    PdfReader, _ = load_pypdf()
    md = PdfReader(sample_pdf).metadata or {}
    assert str(md.get("/Title") or "") == "T"
    assert str(md.get("/Author") or "") == "A"
    assert str(md.get("/Subject") or "") == "S"
    assert str(md.get("/Keywords") or "") == "k1, k2"
    assert str(md.get("/Publisher") or "") == "P"
    # Publication date -> /Date in D:YYYYMMDD form
    assert str(md.get("/Date") or "") == "D:20200512"


def test_embed_pdf_metadata_year_only_publication_date(sample_pdf: str) -> None:
    embed_pdf_metadata(
        sample_pdf,
        title="T",
        author="A",
        subject="",
        keywords="",
        publication_date="1999",
        write_xmp=False,
    )
    PdfReader, _ = load_pypdf()
    md = PdfReader(sample_pdf).metadata or {}
    assert str(md.get("/Date") or "") == "D:1999"


def test_embed_pdf_metadata_writes_xmp_packet(sample_pdf: str) -> None:
    embed_pdf_metadata(
        sample_pdf,
        title="XMP Title",
        author="XMP Author",
        subject="XMP Subj",
        keywords="k1, k2",
        publisher="XMP Pub",
        publication_date="2020-01-02",
        write_xmp=True,
    )
    PdfReader, _ = load_pypdf()
    r = PdfReader(sample_pdf)
    # If pypdf can parse XMP, we'll get an XmpInformation object back.
    xmp = getattr(r, "xmp_metadata", None)
    assert xmp is not None, "XMP packet was not embedded"
    # pypdf exposes dc:title as either a plain string or a {lang: value}
    # dict (x-default key, in our case). Be permissive across versions.
    title = xmp.dc_title
    assert title is not None
    if isinstance(title, dict):
        assert title.get("x-default") == "XMP Title"
    elif isinstance(title, list):
        assert "XMP Title" in title
    else:
        assert str(title) == "XMP Title"


def test_embed_pdf_metadata_rejects_non_pdf_path(tmp_path) -> None:
    p = tmp_path / "not_a_pdf.txt"
    p.write_text("hello")
    with pytest.raises(ValueError, match="not a PDF path"):
        embed_pdf_metadata(str(p), title="t", author="a")


def test_embed_pdf_metadata_raises_for_missing_file(tmp_path) -> None:
    p = tmp_path / "does_not_exist.pdf"
    with pytest.raises(FileNotFoundError):
        embed_pdf_metadata(str(p), title="t", author="a")


def test_embed_pdf_metadata_noop_when_no_metadata(sample_pdf: str) -> None:
    """If nothing is supplied, the file should be unchanged.

    The implementation returns early when metadata dict is empty.
    """
    with open(sample_pdf, "rb") as f:
        before = f.read()
    embed_pdf_metadata(sample_pdf, write_xmp=True)
    with open(sample_pdf, "rb") as f:
        after = f.read()
    assert before == after
