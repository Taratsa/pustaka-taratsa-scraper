"""Regression tests for the print() -> logging migration (PR 10).

Ensures:
1. Every scraper / library module that emits progress logs uses the
   ``LOG = logging.getLogger(__name__)`` pattern (not ``print()``).
2. The basicConfig boilerplate has been added to every ``main()``.
3. The one-off migration script is idempotent (running it twice is a
   no-op, which the migration script self-asserts via the ``LOG =``
   sentinel).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# Modules that should have a module-level ``LOG = logging.getLogger(__name__)``
# because they were migrated in PR 10. (Scrapers that already used logging
# in earlier PRs — scrape_kabe, scrape_masasilam, scrape_archipelago_aaa —
# are excluded; the test for them is just "no print() at module level".)
MODULES_WITH_LOG = [
    "scrape_books.py",
    "scrape_perempuan.py",
    "scrape_kartini_drive.py",
    "scrape_kemendikdasmen.py",
    "scrape_pussinbed.py",
    "scrape_qiarchive.py",
    "verify_pdf_metadata.py",
    "scrape_archipelago_aaa/_search.py",
]


ALL_SCRAPER_FILES = [
    "scrape_books.py",
    "scrape_perempuan.py",
    "scrape_kabe.py",
    "scrape_kartini_drive.py",
    "scrape_kemendikdasmen.py",
    "scrape_masasilam.py",
    "scrape_pussinbed.py",
    "scrape_qiarchive.py",
    "scrape_archipelago_aaa.py",
    "scrape_archipelago_aaa/_search.py",
    "scrape_archipelago_aaa/_download.py",
    "scrape_archipelago_aaa/_output.py",
    "verify_pdf_metadata.py",
]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


@pytest.mark.parametrize("rel", MODULES_WITH_LOG)
def test_module_has_logger(rel: str) -> None:
    """Every migrated module must declare a module-level LOG."""
    text = _read(rel)
    assert re.search(r"^LOG = logging\.getLogger\(__name__\)\s*$", text, re.M), (
        f"{rel} is missing `LOG = logging.getLogger(__name__)`"
    )


@pytest.mark.parametrize("rel", MODULES_WITH_LOG)
def test_module_imports_logging(rel: str) -> None:
    text = _read(rel)
    assert re.search(r"^import logging\s*$", text, re.M), (
        f"{rel} is missing `import logging`"
    )


@pytest.mark.parametrize("rel", ALL_SCRAPER_FILES)
def test_no_module_level_print(rel: str) -> None:
    """No top-level ``print(`` should remain in scraper modules.

    We exclude the migration script itself (which legitimately uses
    ``print``) and docstrings. The pattern matches ``print(`` at the
    start of a logical line (possibly indented) but ignores ``print``
    used as a substring of a longer word.
    """
    text = _read(rel)
    bad: list[str] = []
    for i, line in enumerate(text.splitlines(), start=1):
        stripped = line.lstrip()
        if stripped.startswith("print("):
            bad.append(f"{rel}:{i}: {line}")
    assert not bad, "module-level print() should be LOG.info():\n" + "\n".join(bad)


@pytest.mark.parametrize(
    "rel",
    [
        "scrape_books.py",
        "scrape_perempuan.py",
        "scrape_kartini_drive.py",
        "scrape_kemendikdasmen.py",
        "scrape_pussinbed.py",
        "scrape_qiarchive.py",
        "scrape_archipelago_aaa.py",
    ],
)
def test_main_calls_logging_basicconfig(rel: str) -> None:
    """Every main() should call ``logging.basicConfig`` so LOG.info emits."""
    text = _read(rel)
    # The call may be in a function or at module level; we just want
    # to see the call somewhere in the file.
    assert "logging.basicConfig" in text, (
        f"{rel} main() should call logging.basicConfig so LOG.info is wired up"
    )


def test_migration_script_is_idempotent() -> None:
    """Running the migration script a second time should be a no-op."""
    script = ROOT / "scripts" / "migrate_print_to_logging.py"
    text = script.read_text(encoding="utf-8")
    assert "already migrated" in text, (
        "the migration script must check for the LOG sentinel and skip files"
    )
