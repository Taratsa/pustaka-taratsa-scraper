"""Thin compatibility shim — see :mod:`pustaka.pdf` for the real implementation.

This module is kept so existing per-source scrapers (``scrape_books.py``,
``scrape_kemendikdasmen.py``, ``scrape_kartini_drive.py``, ``scrape_pussinbed.py``)
can continue to ``from pdf_metadata_embed import embed_pdf_metadata`` without
churn. New code should import from ``pustaka.pdf`` directly.
"""

from __future__ import annotations

from pustaka.pdf import (
    PdfMetadataError,
    build_xmp_packet,
    embed_pdf_metadata,
    load_pypdf,
)

__all__ = [
    "PdfMetadataError",
    "build_xmp_packet",
    "embed_pdf_metadata",
    "load_pypdf",
]
