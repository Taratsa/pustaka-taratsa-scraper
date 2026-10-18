"""Tests for pustaka/config.py — the canonical output layout.

This file enforces two project rules:

1. Every source listed in the README has an entry in
   ``DEFAULT_OUTPUT_LAYOUT`` with sensible ``out_dir`` / ``files_dir``
   defaults.

2. The api_kartini source's outputs (api_kartini.json / api_kartini.csv)
   live under ``output/api_kartini/`` — not at the ``output/`` root
   like they used to (PR 9 fix for the layout inconsistency the README
   calls out).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from pustaka.config import DEFAULT_OUTPUT_LAYOUT, SourceLayout, get_layout

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"


SOURCES_IN_README = [
    "langka_logos",
    "perempuan",
    "nonviolent_conflict",
    "masasilam",
    "kabe",
    "kemendikdasmen",
    "archipelago_aaa",
    "pustaka_merdeka_sopi",
    "api_kartini",
    "pussinbed",
    "pustaka_agraria",
    "pustaka_budaya",
]


@pytest.mark.parametrize("source", SOURCES_IN_README)
def test_every_source_has_a_layout(source: str) -> None:
    assert source in DEFAULT_OUTPUT_LAYOUT, f"missing layout for {source!r}"


def test_all_layouts_are_source_layout_instances() -> None:
    for source, layout in DEFAULT_OUTPUT_LAYOUT.items():
        assert isinstance(layout, SourceLayout), f"{source} has non-SourceLayout value"


def test_all_layout_out_dirs_under_output() -> None:
    """Every layout's out_dir should live under output/."""
    for source, layout in DEFAULT_OUTPUT_LAYOUT.items():
        assert layout.out_dir.startswith("output/"), (
            f"{source}.out_dir = {layout.out_dir!r} should be under output/"
        )


def test_api_kartini_layout_matches_readme() -> None:
    """PR 9 fix: api_kartini.csv must live under output/api_kartini/, not output/ root."""
    layout = get_layout("api_kartini")
    assert layout.out_dir == "output/api_kartini"
    assert layout.json_name == "api_kartini.json"
    assert layout.csv_name == "api_kartini.csv"


def test_get_layout_unknown_source_raises() -> None:
    with pytest.raises(KeyError):
        get_layout("nonexistent-source")


def test_readme_output_table_does_not_reference_old_paths() -> None:
    """The old ``output/api_kartini_files`` (and the ``_v2`` fork) must be gone from the README."""
    text = README.read_text(encoding="utf-8")
    assert "api_kartini_files" not in text, (
        "README still references the old output/api_kartini_files path"
    )
    # No _v2 directory forks — the project rule against forking output dirs.
    for line in text.splitlines():
        assert not re.search(r"output/\w+_v2", line), (
            f"README contains an output directory version fork: {line!r}"
        )
