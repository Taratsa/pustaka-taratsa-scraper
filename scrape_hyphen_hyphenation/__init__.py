"""Scraper for the Hyphen— user account on archive.org.

Source: https://archive.org/details/@hyphen_hyphenation?and%5B%5D=mediatype%3A%22texts%22

Unlike collections (e.g. ``openlibrary``), this is a **user account**
page — items are listed under the account holder, not under a
``collection:`` facet. The static ``advancedsearch.php`` endpoint returns
zero hits because items aren't tagged with the username; the SPA at
``/details/@hyphen_hyphenation`` resolves them through the
``/services/search/beta/page_production/`` endpoint with
``page_type=account_details`` + ``page_target=%40<user>``.

The package is split into modules to respect the project's 800-line
per-file cap; the top-level ``scrape_hyphen_hyphenation.py`` is a thin
CLI entry point.

- :mod:`scrape_hyphen_hyphenation._search` — SPA pagination + per-item metadata
- :mod:`scrape_hyphen_hyphenation._download` — PDF/EPUB download + metadata embed
- :mod:`scrape_hyphen_hyphenation._output` — books.json / books.csv / files manifest
"""

from __future__ import annotations

ACCOUNT_ID = "@hyphen_hyphenation"
PUBLISHER = "Hyphen—"
# The filter the source URL applies — kept here so search/output can
# record it for reproducibility and to defend against silent drift.
MEDIATYPE_FILTER = "texts"
