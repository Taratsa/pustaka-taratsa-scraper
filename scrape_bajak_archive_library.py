#!/usr/bin/env python3
"""
Thin entrypoint for scraping https://archive.org/details/@bajak_archive_library

Delegates to scrape_archipelago_aaa.main() with the account pinned to the
Bajak Archive & Library uploader (bajakarsip@protonmail.com).
"""

from __future__ import annotations

import importlib.util
import sys

_SOURCE = __file__.rsplit("/", 1)[-1]
_SPEC = importlib.util.spec_from_file_location(
    "scrape_archipelago_aaa_entry", "scrape_archipelago_aaa.py"
)
assert _SPEC and _SPEC.loader
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)

sys.argv = [
    sys.argv[0],
    "--account-id",
    "@bajak_archive_library",
    "--uploader-email",
    "bajakarsip@protonmail.com",
    "--publisher",
    "Bajak Archive & Library",
    "--out-dir",
    "output/bajak-archive-library",
    "--files-dir",
    "output/bajak-archive-library/files",
] + sys.argv[1:]

_MODULE.main()
