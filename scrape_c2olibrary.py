#!/usr/bin/env python3
"""Scrape the text uploads from https://archive.org/details/@c2olibrary."""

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
    "@c2olibrary",
    "--uploader-email",
    "info@c2o-library.net",
    "--mediatype",
    "texts",
    "--publisher",
    "C2O library",
    "--out-dir",
    "output/c2olibrary",
    "--files-dir",
    "output/c2olibrary/files",
] + sys.argv[1:]

_MODULE.main()
