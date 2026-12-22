"""Embed title/author/subject/keywords into a PDF (Info dict + optional XMP).

This module is the promoted, well-tested version of the original
``pdf_metadata_embed.py``. The top-level file remains as a thin re-export
shim so the existing per-source scrapers keep importing it without churn.

Field semantics (PDF spec):

- ``/Date``           — date the work was published / created (no time).
                         Many PDF readers treat this as "publication year".
- ``/CreationDate``   — timestamp the PDF document itself was produced.
- ``/ModDate``        — timestamp of the last modification of the file.

For a book that you are embedding into a digital library, set
``publication_date`` to the book's pub date; ``creation_date`` is for the
PDF's own metadata, not the book's.

The XMP packet exposes ``dc:date`` (Dublin Core) which we set to the
publication date by default.
"""

from __future__ import annotations

import logging
import os
import re
import xml.sax.saxutils as saxutils
from typing import Any, Optional, Tuple

logger = logging.getLogger(__name__)

__all__ = ["load_pypdf", "build_xmp_packet", "embed_pdf_metadata", "PdfMetadataError"]


class PdfMetadataError(Exception):
    """Raised when a PDF metadata operation fails in an unexpected way."""


def load_pypdf() -> Tuple[Any, Any]:
    """Import and return ``(PdfReader, PdfWriter)`` from pypdf.

    ``pypdf`` is declared in ``pyproject.toml``; this helper exists for the
    pre-existing call sites that lazily import. It will raise ImportError
    if pypdf is not installed — there is no fallback to a vendored copy
    (the old ``.pydeps/`` workaround was removed when pypdf was promoted
    to a hard dependency in PR 4).
    """
    from pypdf import PdfReader, PdfWriter  # type: ignore[import-not-found]

    return PdfReader, PdfWriter


# ----- XMP packet builder ----------------------------------------------------


def _split_topics(value: str) -> list:
    """Split a ';'-separated topic string into individual tags (empty items dropped)."""
    return [t.strip() for t in (value or "").split(";") if t.strip()]


def build_xmp_packet(
    *,
    title: str,
    author: str,
    subject: str,
    keywords: str,
    publisher: str = "",
    creation_date: str = "",
    description: str = "",
) -> bytes:
    """Build a Dublin Core XMP packet for the given fields.

    The packet is well-formed XML and starts with the standard XMP
    PI/header. Empty optional fields are omitted entirely (rather than
    emitted as empty strings) so calibre / calibre-web don't display
    blank rows.
    """

    def esc(s: str) -> str:
        return saxutils.escape(s or "")

    publisher_block = ""
    if publisher.strip():
        publisher_block = (
            "\n      <dc:publisher>"
            "\n        <rdf:Bag>"
            f"\n          <rdf:li>{esc(publisher)}</rdf:li>"
            "\n        </rdf:Bag>"
            "\n      </dc:publisher>"
        )

    date_block = ""
    if creation_date.strip():
        date_block = (
            "\n      <dc:date>"
            "\n        <rdf:Bag>"
            f"\n          <rdf:li>{esc(creation_date)}</rdf:li>"
            "\n        </rdf:Bag>"
            "\n      </dc:date>"
        )

    # Only emit dc:description when the caller supplies a real one. It used
    # to mirror `subject`, which put junk (e.g. a language tag) in the
    # description field that calibre-web shows as the book blurb.
    description_block = ""
    if description.strip():
        description_block = (
            "\n      <dc:description>"
            "\n        <rdf:Alt>"
            f"\n          <rdf:li xml:lang='x-default'>{esc(description)}</rdf:li>"
            "\n        </rdf:Alt>"
            "\n      </dc:description>"
        )

    xmp = (
        "<?xpacket begin='\ufeff' id='W5M0MpCehiHzreSzNTczkc9d'?>"
        "\n<x:xmpmeta xmlns:x='adobe:ns:meta/'>"
        "\n  <rdf:RDF xmlns:rdf='http://www.w3.org/1999/02/22-rdf-syntax-ns#'"
        "\n           xmlns:dc='http://purl.org/dc/elements/1.1/'>"
        "\n    <rdf:Description rdf:about=''>"
        "\n      <dc:title>"
        "\n        <rdf:Alt>"
        "\n          <rdf:li xml:lang='x-default'>" + esc(title) + "</rdf:li>"
        "\n        </rdf:Alt>"
        "\n      </dc:title>"
        "\n      <dc:creator>"
        "\n        <rdf:Seq>"
        "\n          <rdf:li>" + esc(author) + "</rdf:li>"
        "\n        </rdf:Seq>"
        "\n      </dc:creator>"
        "\n      <dc:subject>"
        "\n        <rdf:Bag>"
        + "".join("\n          <rdf:li>" + esc(t) + "</rdf:li>" for t in _split_topics(subject))
        + "\n        </rdf:Bag>"
        "\n      </dc:subject>"
        # `dc:subject` used to be written from `keywords`, so every caller
        # passing `subject=` had it silently dropped while the keyword list
        # masqueraded as the subject. Keywords get their own bag.
        "\n      <dc:keywords>"
        "\n        <rdf:Bag>"
        + "".join("\n          <rdf:li>" + esc(t) + "</rdf:li>" for t in _split_topics(keywords))
        + "\n        </rdf:Bag>"
        "\n      </dc:keywords>"
        f"{description_block}{publisher_block}{date_block}"
        "\n    </rdf:Description>"
        "\n  </rdf:RDF>"
        "\n</x:xmpmeta>"
        "\n<?xpacket end='w'?>"
    )
    return xmp.encode("utf-8")


# ----- Date parsing ----------------------------------------------------------

# Match a date in one of:
#   YYYY-MM-DD     -> /Date D:YYYYMMDD
#   YYYY-MM        -> /Date D:YYYYMM
#   YYYY           -> /Date D:YYYY
_DATE_PREFIX_RE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")


def _date_to_pdf_prefix(value: str) -> Optional[str]:
    """Convert a human date string to a PDF ``D:YYYY[MM[DD]]`` prefix.

    Returns None if the value is empty or doesn't look like a year / date.
    The output is the *prefix* of a PDF date field; callers should append
    time-of-day information themselves if they have it.
    """
    if not value:
        return None
    m = _DATE_PREFIX_RE.match(value.strip())
    if not m:
        return None
    parts = [m.group(1)]
    if m.group(2):
        parts.append(m.group(2))
    if m.group(3):
        parts.append(m.group(3))
    return "D:" + "".join(parts)


# ----- Public: embed metadata -----------------------------------------------


def embed_pdf_metadata(
    pdf_path: str,
    *,
    title: str = "",
    author: str = "",
    subject: str = "",
    keywords: str = "",
    publisher: str = "",
    publication_date: str = "",
    creation_date: str = "",
    description: str = "",
    write_xmp: bool = True,
    backup: bool = False,
) -> None:
    """Rewrite ``pdf_path`` in place with embedded metadata.

    Writes:

    - Standard PDF Info dict entries (``/Title``, ``/Author``,
      ``/Subject``, ``/Keywords``, ``/Publisher``).
    - ``/Date`` for the publication date, ``/CreationDate`` for the
      PDF's own creation timestamp. (See module docstring for the
      distinction.)
    - An XMP packet exposing the same fields as Dublin Core.

    The implementation uses ``pypdf``'s ``PdfWriter``, which re-encodes
    the PDF. This is the safe cross-version path; if a future requirement
    needs an incremental update, swap to ``pikepdf`` and add a flag.
    """
    if not os.path.isfile(pdf_path):
        raise FileNotFoundError(pdf_path)
    if not pdf_path.lower().endswith(".pdf"):
        raise ValueError("not a PDF path")

    metadata: dict = {}
    if title:
        metadata["/Title"] = title
    if author:
        metadata["/Author"] = author
    if subject:
        metadata["/Subject"] = subject
    if keywords:
        metadata["/Keywords"] = keywords
    if publisher.strip():
        metadata["/Publisher"] = publisher.strip()

    # /Date is the work's publication date; /CreationDate is the PDF's
    # own creation timestamp. The two are usually different.
    pdf_date = _date_to_pdf_prefix(publication_date)
    if pdf_date:
        metadata["/Date"] = pdf_date
    pdf_creation = _date_to_pdf_prefix(creation_date)
    if pdf_creation:
        metadata["/CreationDate"] = pdf_creation

    if not metadata and not write_xmp:
        # Nothing to embed and no XMP requested — leave the file alone.
        return

    # If we have nothing to put *into* the XMP packet, also skip it.
    # (build_xmp_packet with all-empty fields would produce a packet
    # with empty <dc:title> etc., which calibre renders as a row of
    # blank entries — strictly worse than no packet at all.)
    if not metadata:
        write_xmp = False

    if backup:
        bak_path = pdf_path + ".bak"
        if not os.path.exists(bak_path):
            with open(pdf_path, "rb") as src, open(bak_path, "wb") as dst:
                dst.write(src.read())

    PdfReader, PdfWriter = load_pypdf()
    reader = PdfReader(pdf_path)
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)

    if metadata:
        writer.add_metadata(metadata)

    if write_xmp:
        _attach_xmp_packet(
            writer,
            title=title,
            author=author,
            subject=subject,
            keywords=keywords,
            publisher=publisher,
            creation_date=publication_date or creation_date,
            description=description,
        )

    # Use a short fixed-length temp name in the same directory. Appending a
    # suffix to the source filename breaks on long catalogue names (ENAMETOOLONG).
    import tempfile

    tmp_fd, tmp_path = tempfile.mkstemp(
        prefix=".pdfmeta-", suffix=".tmp", dir=os.path.dirname(os.path.abspath(pdf_path))
    )
    os.close(tmp_fd)
    try:
        with open(tmp_path, "wb") as f:
            writer.write(f)
        os.replace(tmp_path, pdf_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def _attach_xmp_packet(
    writer: Any,
    *,
    title: str,
    author: str,
    subject: str,
    keywords: str,
    publisher: str,
    creation_date: str,
    description: str = "",
) -> None:
    """Attach an XMP /Metadata stream to ``writer`` if pypdf supports it.

    The previous implementation silently swallowed any exception from
    this block with ``except Exception: pass``. That made XMP-write
    failures completely invisible — the caller would think the metadata
    was written, but only the Info dict was updated. We now log a
    warning instead so the failure surfaces in logs.
    """
    try:
        from pypdf.generic import DecodedStreamObject, NameObject  # type: ignore
    except ImportError:
        logger.warning(
            "XMP packet skipped: pypdf.generic.{DecodedStreamObject,NameObject} "
            "not importable in this pypdf version."
        )
        return

    xmp_bytes = build_xmp_packet(
        title=title,
        author=author,
        subject=subject,
        keywords=keywords,
        publisher=publisher,
        creation_date=creation_date,
        description=description,
    )
    try:
        xmp_stream = DecodedStreamObject()
        xmp_stream.set_data(xmp_bytes)
        xmp_stream.update(
            {
                NameObject("/Type"): NameObject("/Metadata"),
                NameObject("/Subtype"): NameObject("/XML"),
            }
        )
        root = writer._root_object  # type: ignore[attr-defined]
        root[NameObject("/Metadata")] = writer._add_object(xmp_stream)  # type: ignore[attr-defined]
    except Exception as e:
        # This used to be `pass` — log it instead so the XMP failure is
        # visible to the caller. We do not raise: the Info dict has
        # already been written and the file is still in a valid state.
        logger.warning(
            "XMP packet not attached (Info dict was written successfully): %s: %s",
            type(e).__name__,
            e,
        )
