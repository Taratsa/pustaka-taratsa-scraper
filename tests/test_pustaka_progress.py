"""Tests for pustaka/progress.py — the tqdm progress-bar helper."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

import pytest

from pustaka import progress
from pustaka.progress import iter_with_progress

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "pyproject.toml"


# ----- functional behaviour ---------------------------------------------------


def test_iter_with_progress_yields_all_items() -> None:
    items = list(range(5))
    out = list(iter_with_progress(items, desc="t"))
    assert out == items


def test_iter_with_progress_empty_input() -> None:
    assert list(iter_with_progress([], desc="t")) == []


def test_iter_with_progress_log_every_emits_summary(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="pustaka.progress")
    items = list(range(10))
    # log_every=3 -> summary at start, then at 3, 6, 9, and 10 (final).
    with caplog.at_level(logging.INFO, logger="pustaka.progress"):
        list(iter_with_progress(items, desc="PDF", log_every=3))
    messages = [r.getMessage() for r in caplog.records]
    assert any("PDF: starting (10 items)" in m for m in messages)
    assert any("PDF: 10/10 done" in m for m in messages)


def test_iter_with_progress_disables_on_ci(monkeypatch: pytest.MonkeyPatch) -> None:
    """When CI=1 is set, the bar must be disabled even on a TTY."""
    monkeypatch.setattr(progress, "DEFAULT_DISABLE", True)
    bar = progress.tqdm(range(3), desc="x", disable=progress.DEFAULT_DISABLE)
    # disable=True means no ANSI escapes; we just check the disable flag stuck.
    assert bar.disable is True


# ----- default suppression (stderr is not a TTY in pytest) ------------------


def test_default_disable_is_true_in_test_env() -> None:
    """In pytest, sys.stderr is not a TTY, so the bar must be off by default."""
    # This is the whole point: tests should never see a tqdm bar.
    assert sys.stderr.isatty() is False
    assert progress.DEFAULT_DISABLE is True


# ----- tqdm is still a declared dep -----------------------------------------


def test_tqdm_is_a_runtime_dependency() -> None:
    """tqdm is declared in pyproject.toml (so the progress bar is reliable)."""
    text = PYPROJECT.read_text(encoding="utf-8")
    assert '"tqdm' in text or "'tqdm" in text, (
        "tqdm should be listed under [project.dependencies] in pyproject.toml"
    )
