"""pustaka — shared helpers for the pustaka-taratsa-scraper project.

This package collects the small, well-tested utilities that used to be
duplicated across the per-source scraper modules (slugification, content-type
sniffing, retrying HTTP, manifest serialization, etc.).

The canonical implementations live here. The per-source scraper modules
(`scrape_books.py`, `scrape_kabe.py`, etc.) keep their historical
underscore-prefixed names as thin re-exports so existing call sites (and the
tests) keep working without churn.
"""

from __future__ import annotations

__all__ = ["io", "http", "manifest", "cli"]
