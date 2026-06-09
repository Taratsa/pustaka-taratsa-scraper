"""Scraper for the Archipelago Anti-Authoritarian Archive on archive.org.

This package was split out of the single ``scrape_archipelago_aaa.py``
file to satisfy the project's 800-line-per-file cap. The top-level
``scrape_archipelago_aaa.py`` is a thin entry point that only contains
``main()``; the implementation lives here:

- :mod:`scrape_archipelago_aaa._search` — search + per-item metadata fetch
- :mod:`scrape_archipelago_aaa._download` — PDF/EPUB download + metadata embed
- :mod:`scrape_archipelago_aaa._output` — books.json / books.csv / files manifest
"""

from __future__ import annotations

ACCOUNT_ID = "@archipelago-anti-authoritarian-archive"
UPLOADER_EMAIL = "archipelagoanarchistarchive@protonmail.com"
PUBLISHER = "Archipelago Anti-Authoritarian Archive"
