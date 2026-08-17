"""Regression tests: the long per-item / per-page loops in each scraper
must use ``pustaka.progress.iter_with_progress`` so that users see a live
``tqdm`` bar (and tests see no visual noise).

These tests intentionally do not import the scrapers — importing
``scrape_kemendikdasmen`` would start a sys.exit on --help. We just
read the source and assert the symbol is referenced.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (scraper-file, regex matching the loops we want to keep wrapped).
# The bar is wired by calling iter_with_progress(...) on the iterable.
EXPECTED = [
    (
        ROOT / "scrape_books.py",
        [
            r"iter_with_progress\(\s*range\(start_page, end_page \+ 1\)",
            r"iter_with_progress\(\s*books,\s*desc=\"docs\"",
            r"iter_with_progress\(\s*books,\s*desc=\"covers\"",
        ],
    ),
    (
        ROOT / "scrape_perempuan.py",
        [
            r"iter_with_progress\(\s*selected,\s*desc=\"collections\"",
            r"iter_with_progress\(\s*pdf_items,\s*desc=\"pdfs\"",
        ],
    ),
    (
        ROOT / "scrape_masasilam.py",
        [
            r"iter_with_progress\(\s*range\(start_page, end_page \+ 1\)",
        ],
    ),
    (
        ROOT / "scrape_kemendikdasmen.py",
        [
            r"iter_with_progress\(\s*items,\s*desc=f?[\"']items",
            r"iter_with_progress\(\s*items,\s*desc=[\"']pdf-meta[\"']",
        ],
    ),
    (
        ROOT / "scrape_kartini_drive.py",
        [
            r"iter_with_progress\(\s*items,\s*desc=[\"']drive[\"']",
        ],
    ),
]


def test_every_long_loop_uses_iter_with_progress() -> None:
    missing: list[str] = []
    for path, patterns in EXPECTED:
        text = path.read_text(encoding="utf-8")
        for pattern in patterns:
            if not re.search(pattern, text):
                missing.append(f"{path.relative_to(ROOT)}: missing /{pattern}/")
    assert not missing, (
        "These scrapers should use pustaka.progress.iter_with_progress for "
        "their per-item / per-page loops so users get a tqdm bar:\n  "
        + "\n  ".join(missing)
    )


def test_every_scraper_imports_iter_with_progress() -> None:
    """A future refactor that drops the import should fail this test."""
    for path, _patterns in EXPECTED:
        text = path.read_text(encoding="utf-8")
        assert "from pustaka.progress import iter_with_progress" in text, (
            f"{path.relative_to(ROOT)} should import iter_with_progress"
        )
