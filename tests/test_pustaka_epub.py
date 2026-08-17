"""Tests for pustaka/epub.py — Dublin Core metadata embedding in the OPF."""

from __future__ import annotations

import zipfile
import xml.etree.ElementTree as ET

import pytest

from pustaka.epub import EpubMetadataError, embed_epub_metadata

_DC_NS = "http://purl.org/dc/elements/1.1/"


def _build_epub(tmp_path, *, with_title: bool = True) -> str:
    """Build a minimal valid EPUB and return its path."""
    root = tmp_path / "book"
    (root / "META-INF").mkdir(parents=True)
    (root / "mimetype").write_text("application/epub+zip")
    (root / "META-INF" / "container.xml").write_text(
        '<?xml version="1.0"?>'
        '<container version="1.0" '
        'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="content.opf" '
        'media-type="application/oebps-package+xml"/></rootfiles>'
        "</container>"
    )
    title = (
        "<dc:title>Old Title</dc:title>" if with_title else ""
    )
    (root / "content.opf").write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
        'unique-identifier="uid">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        '<dc:identifier id="uid">urn:test:1</dc:identifier>'
        f"{title}"
        '<dc:creator>Old Author</dc:creator>'
        "</metadata>"
        '<manifest><item id="c1" href="chapter1.xhtml" '
        'media-type="application/xhtml+xml"/></manifest>'
        '<spine><itemref idref="c1"/></spine>'
        "</package>"
    )
    (root / "chapter1.xhtml").write_text(
        '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>hi</p></body></html>'
    )

    epub_path = tmp_path / "sample.epub"
    with zipfile.ZipFile(epub_path, "w") as z:
        z.write(root / "mimetype", "mimetype", compress_type=zipfile.ZIP_STORED)
        for rel in ("META-INF/container.xml", "content.opf", "chapter1.xhtml"):
            z.write(root / rel, rel)
    return str(epub_path)


def _read_opf(epub_path: str) -> ET.Element:
    with zipfile.ZipFile(epub_path) as z:
        return ET.fromstring(z.read("content.opf"))


def _dc_values(opf: ET.Element, field: str) -> list:
    return [el.text or "" for el in opf.iter(f"{{{_DC_NS}}}{field}")]


def test_embed_updates_existing_and_adds_missing(tmp_path) -> None:
    epub_path = _build_epub(tmp_path)
    embed_epub_metadata(
        epub_path,
        title="New Title",
        author="New Author",
        subject="Politik, Sejarah",
        publisher="Penerbit X",
        publication_date="1955-01-01",
    )
    opf = _read_opf(epub_path)
    assert _dc_values(opf, "title") == ["New Title"]
    assert _dc_values(opf, "creator") == ["New Author"]
    assert _dc_values(opf, "subject") == ["Politik, Sejarah"]
    assert _dc_values(opf, "publisher") == ["Penerbit X"]
    assert _dc_values(opf, "date") == ["1955-01-01"]


def test_embed_noop_when_all_fields_empty(tmp_path) -> None:
    epub_path = _build_epub(tmp_path)
    before = open(epub_path, "rb").read()
    embed_epub_metadata(epub_path)
    after = open(epub_path, "rb").read()
    assert before == after


def test_embed_removes_duplicate_dc_elements(tmp_path) -> None:
    epub_path = _build_epub(tmp_path)
    embed_epub_metadata(epub_path, title="T", author="A", subject="S")
    embed_epub_metadata(epub_path, title="T2", author="A", subject="S2")
    opf = _read_opf(epub_path)
    assert len(_dc_values(opf, "title")) == 1
    assert _dc_values(opf, "title") == ["T2"]
    assert _dc_values(opf, "subject") == ["S2"]


def test_embed_backup_created(tmp_path) -> None:
    epub_path = _build_epub(tmp_path)
    embed_epub_metadata(epub_path, title="T", author="A", backup=True)
    assert (tmp_path / "sample.epub.bak").exists()


def test_embed_rejects_non_epub_path(tmp_path) -> None:
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF-1.4")
    with pytest.raises(ValueError):
        embed_epub_metadata(str(p))


def test_embed_missing_container_raises(tmp_path) -> None:
    p = tmp_path / "broken.epub"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("content.opf", "<package/>")
    with pytest.raises(EpubMetadataError):
        embed_epub_metadata(str(p), title="T")
