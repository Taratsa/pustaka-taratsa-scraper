"""Scraper for the Arsip Bawah Tanah account on archive.org.

Source: https://archive.org/details/@arsip_bawah_tanah

Listing strategy (2026-10-19): this is a **user account** page, not a
collection — items are not tagged with the username, so ``advancedsearch``
returns zero hits for the ``@handle`` (that is why
``scrape_hyphen_hyphenation`` had to paginate the private SPA
``page_production`` endpoint). The ``uploader`` field, however, is indexed
with the account's **email**, which makes the official ``internetarchive``
library (declared dep, 5.8.0) a complete listing replacement:

    uploader:"arsipbawahtanah@protonmail.com" AND mediatype:texts

Verified 2026-10-19: 170/170 items in under 2s including pagination —
exact match with the account page count. ``UPLOADER_EMAIL`` was read from
any item's ``archive.org/metadata`` (``uploader`` key) and is the
*searchable* key; ``ACCOUNT_ID`` stays the human-facing provenance slug.

Package layout mirrors ``scrape_hyphen_hyphenation``:

- :mod:`._search` — account listing via the lib + per-item metadata +
  best-file selection (Text PDF over image PDF, EPUB next)
- :mod:`._download` — lib download with published-MD5 verification +
  Dublin Core / XMP embed
- :mod:`._output` — books.json / books.csv / calibre import / manifests
"""

from __future__ import annotations

ACCOUNT_ID = "@arsip_bawah_tanah"
UPLOADER_EMAIL = "arsipbawahtanah@protonmail.com"
PUBLISHER = "Arsip Bawah Tanah"
# The filter the source URL applies — kept here so search/output can
# record it for reproducibility and to defend against silent drift.
MEDIATYPE_FILTER = "texts"
