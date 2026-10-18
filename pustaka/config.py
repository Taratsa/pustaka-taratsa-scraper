"""Project-wide configuration constants and the canonical output layout.

The single source of truth for where each source's outputs live on
disk. Per-source scrapers should import ``DEFAULT_OUTPUT_LAYOUT`` and
derive their ``--out-dir`` defaults from it, rather than hard-coding
``output/<source>`` in their argparse.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class SourceLayout:
    """Where a single source's outputs live on disk.

    ``json_name`` / ``csv_name`` are the filenames used inside ``out_dir``
    (e.g. ``books.json`` for sources that emit one record per book, or
    ``api_kartini.json`` for sources that already have a stable name).
    """

    out_dir: str
    files_dir: str
    json_name: str = "books.json"
    csv_name: str = "books.csv"


# Canonical output layout — keep this in sync with README.md.
DEFAULT_OUTPUT_LAYOUT: Dict[str, SourceLayout] = {
    "langka_logos": SourceLayout("output/langka_logos", "output/langka_logos/docs"),
    "masasilam": SourceLayout("output/masasilam", "output/masasilam/files"),
    "kabe": SourceLayout("output/kabe", "output/kabe/files"),
    "kemendikdasmen": SourceLayout(
        "output/kemendikdasmen/subjects", "output/kemendikdasmen/files"
    ),
    "archipelago_aaa": SourceLayout(
        "output/archipelago-aaa", "output/archipelago-aaa/files"
    ),
    "pustaka_merdeka_sopi": SourceLayout(
        "output/pustaka-merdeka-sopi", "output/pustaka-merdeka-sopi/files"
    ),
    "api_kartini": SourceLayout(
        "output/api_kartini",
        "output/api_kartini/files",
        json_name="api_kartini.json",
        csv_name="api_kartini.csv",
    ),
    "pussinbed": SourceLayout("output/pussinbed", "output/pussinbed/files"),
    "pustaka_agraria": SourceLayout(
        "output/pustaka_agraria", "output/pustaka_agraria/files"
    ),
    "perempuan": SourceLayout("output/perempuan", "output/perempuan/files"),
    "nonviolent_conflict": SourceLayout(
        "output/nonviolent_conflict", "output/nonviolent_conflict/files"
    ),
    "kontras": SourceLayout("output/kontras", "output/kontras/files"),
    "pustaka_budaya": SourceLayout(
        "output/pustaka_budaya", "output/pustaka_budaya/files"
    ),
    "koalisiseni": SourceLayout("output/koalisiseni", "output/koalisiseni/files"),
    "sea_anarchist_library": SourceLayout(
        "output/sea-anarchist-library", "output/sea-anarchist-library/files"
    ),
}


def get_layout(source: str) -> SourceLayout:
    """Return the layout for ``source`` or raise ``KeyError``."""
    return DEFAULT_OUTPUT_LAYOUT[source]
