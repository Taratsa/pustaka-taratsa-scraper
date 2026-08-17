#!/usr/bin/env python3
"""
Thin entrypoint for scraping https://archive.org/details/@bebaskanbuku

Delegates to scrape_archipelago_aaa.main() with the account pinned to the
bebaskanbuku uploader.
"""

from __future__ import annotations

import importlib.util
import sys

_SPEC = importlib.util.spec_from_file_location(
    "scrape_archipelago_aaa_entry", "scrape_archipelago_aaa.py"
)
assert _SPEC and _SPEC.loader
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)

sys.argv = [
    sys.argv[0],
    "--account-id",
    "@bebaskanbuku",
    "--uploader-email",
    "bebaskanbuku",
    "--publisher",
    "Bebaskan Buku",
    "--out-dir",
    "output/bebaskanbuku",
    "--files-dir",
    "output/bebaskanbuku/files",
] + sys.argv[1:]

_MODULE.main()
