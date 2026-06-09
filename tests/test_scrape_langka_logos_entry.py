"""Tests for the scrape_langka_logos entry point.

This file enforces two project rules:

1. ``scrape_langka_logos.py`` is the canonical entry point for the Langka
   Logos scraper; ``scrape_books.py`` is the underlying implementation. The
   shim must keep delegating to ``scrape_books.main``.

2. The dead-weight files ``main.py`` and ``debug_kabe.py`` (the original
   placeholder and ad-hoc debug script) must not be reintroduced.
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_scrape_langka_logos_resolves_main() -> None:
    mod = importlib.import_module("scrape_langka_logos")
    assert hasattr(mod, "main"), "scrape_langka_logos must expose a main()"
    assert mod.main is importlib.import_module("scrape_books").main


def test_scrape_langka_logos_runs_as_script() -> None:
    """``python scrape_langka_logos.py --help`` should print help text."""
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, "scrape_langka_logos.py", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "langka.logosid.app" in result.stdout


@pytest.mark.parametrize("name", ["main.py", "debug_kabe.py"])
def test_dead_weight_file_does_not_exist(name: str) -> None:
    """The placeholder ``main.py`` and ad-hoc ``debug_kabe.py`` are gone."""
    assert not (ROOT / name).exists(), f"{name} should have been removed"


def test_no_references_to_removed_files() -> None:
    """No other module should import from main.py or debug_kabe.py.

    The patterns deliberately don't match the language keyword ``main``
    (function name) or the descriptive text in this test file.
    """
    for py in ROOT.glob("*.py"):
        if py.name == "test_scrape_langka_logos_entry.py":
            continue  # this file is allowed to mention them by name
        text = py.read_text(encoding="utf-8")
        # Match ``import main`` only when it's a top-level statement, not
        # part of ``from scrape_books import main`` or ``def main()``.
        for line in text.splitlines():
            stripped = line.lstrip()
            if stripped.startswith("import main"):
                pytest.fail(f"{py.name} imports from removed main.py: {line!r}")
            if stripped.startswith("from main"):
                pytest.fail(f"{py.name} imports from removed main.py: {line!r}")
            if "debug_kabe" in line:
                pytest.fail(f"{py.name} references removed debug_kabe.py: {line!r}")
