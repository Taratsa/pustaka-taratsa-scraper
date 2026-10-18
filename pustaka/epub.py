"""Embed title/author/subject/etc. into an EPUB (Dublin Core in the OPF).

EPUB files are ZIP containers. The book metadata lives in the OPF file
(``package.opf``) under ``<metadata>`` as Dublin Core elements
(``<dc:title>``, ``<dc:creator>``, ``<dc:subject>``, ``<dc:description>``,
``<dc:publisher>``, ``<dc:date>``).

This module rewrites the OPF in place, preserving every other entry in
the archive byte-for-byte, and writes the result back atomically.
"""

from __future__ import annotations

import io
import logging
import os
import shutil
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from typing import Optional

logger = logging.getLogger(__name__)

_OPF_NS = "http://www.idpf.org/2007/opf"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"

_NS_MAP = {
    "opf": _OPF_NS,
    "dc": _DC_NS,
}

_DC_FIELDS = (
    ("title", "title"),
    ("creator", "author"),
    ("subject", "subject"),
    ("description", "description"),
    ("publisher", "publisher"),
    ("date", "publication_date"),
)


class EpubMetadataError(Exception):
    """Raised when an EPUB metadata operation fails."""


def _register_namespaces() -> None:
    ET.register_namespace("opf", _OPF_NS)
    ET.register_namespace("dc", _DC_NS)


def _locate_opf(epub: zipfile.ZipFile) -> Optional[str]:
    """Return the OPF path inside the EPUB (via META-INF/container.xml)."""
    try:
        container_xml = epub.read("META-INF/container.xml")
    except KeyError:
        raise EpubMetadataError("EPUB has no META-INF/container.xml")
    container_ns = "{" + _CONTAINER_NS + "}"
    root = ET.fromstring(container_xml)
    for rootfile in root.iter(f"{container_ns}rootfile"):
        path = rootfile.get(f"{container_ns}full-path") or rootfile.get("full-path")
        if path:
            return path
    raise EpubMetadataError("container.xml declares no rootfile")


def _set_dc_field(
    metadata: ET.Element, *, field: str, value: str
) -> None:
    """Set one Dublin Core field on the OPF metadata element.

    Updates the first matching ``dc:<field>`` element in place (removing
    any duplicates); appends a new element when none exists.
    """
    value = (value or "").strip()
    if not value:
        return
    matches = [
        el
        for el in metadata.findall(f"{{{_DC_NS}}}{field}")
        if el.tag == f"{{{_DC_NS}}}{field}"
    ]
    if matches:
        first = matches[0]
        first.text = value
        for extra in matches[1:]:
            metadata.remove(extra)
        return
    el = ET.SubElement(metadata, f"{{{_DC_NS}}}{field}")
    el.set("id", f"dc-{field}")
    el.text = value


def _build_opf_xml(opf_bytes: bytes, **fields: str) -> bytes:
    _register_namespaces()
    root = ET.fromstring(opf_bytes)
    metadata = root.find(f"{{{_OPF_NS}}}metadata")
    if metadata is None:
        # Some EPUBs put metadata without an opf: prefix on the root.
        metadata = root.find("metadata")
    if metadata is None:
        raise EpubMetadataError("OPF has no <metadata> element")

    for field, kw in _DC_FIELDS:
        value = fields.get(kw, "")
        if value:
            _set_dc_field(metadata, field=field, value=value)

    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return xml_bytes


def embed_epub_metadata(
    epub_path: str,
    *,
    title: str = "",
    author: str = "",
    subject: str = "",
    description: str = "",
    keywords: str = "",
    publisher: str = "",
    publication_date: str = "",
    creation_date: str = "",
    write_xmp: bool = True,
    backup: bool = False,
) -> None:
    """Rewrite ``epub_path`` in place with embedded Dublin Core metadata.

    Mirrors :func:`pustaka.pdf.embed_pdf_metadata`'s signature. The
    ``write_xmp`` and ``creation_date`` arguments are accepted for parity
    but have no EPUB equivalent (EPUB has no XMP; ``dc:date`` covers the
    publication date).
    """
    if not os.path.isfile(epub_path):
        raise FileNotFoundError(epub_path)
    if not epub_path.lower().endswith(".epub"):
        raise ValueError("not an EPUB path")

    values = {
        "title": title,
        "author": author,
        "subject": subject or keywords,
        "description": description,
        "publisher": publisher,
        "publication_date": publication_date or creation_date,
    }
    if not any(values.values()):
        return

    if backup:
        bak_path = epub_path + ".bak"
        if not os.path.exists(bak_path):
            shutil.copy2(epub_path, bak_path)

    try:
        with zipfile.ZipFile(epub_path, "r") as epub:
            entries = [(i, epub.read(i.filename)) for i in epub.infolist()]
            opf_path = _locate_opf(epub)
            opf_bytes = epub.read(opf_path)
    except EpubMetadataError:
        raise
    except Exception as e:
        raise EpubMetadataError(f"failed to read EPUB: {e}") from e

    new_opf = _build_opf_xml(opf_bytes, **values)

    # Create the temp file next to the target, not in tempfile's default
    # directory: os.replace() below is only atomic within one filesystem,
    # and TMPDIR may be a different mount from the destination.
    tmp_fd, tmp_path = tempfile.mkstemp(
        dir=os.path.dirname(epub_path) or None,
        prefix=os.path.basename(epub_path) + ".",
        suffix=".epub",
    )
    os.close(tmp_fd)
    try:
        with zipfile.ZipFile(tmp_path, "w") as out:
            for info, raw in entries:
                if info.filename == opf_path:
                    zinfo = zipfile.ZipInfo(
                        info.filename,
                        date_time=info.date_time,
                    )
                    zinfo.compress_type = zipfile.ZIP_DEFLATED
                    zinfo.external_attr = info.external_attr
                    out.writestr(zinfo, new_opf)
                else:
                    out.writestr(info, raw)
        os.replace(tmp_path, epub_path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    logger.info("embedded metadata into %s", os.path.basename(epub_path))
