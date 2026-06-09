"""Manifest dataclasses + serialization for per-book download tracking.

A "manifest" in this project is a JSON / CSV file describing the outcome of
attempting to download each book (or each document) from a source. The
shared shape is:

    {
        "slug":   <stable per-book id>,
        "title":  <display title>,
        ...
        "status": "downloaded" | "skipped" | "failed",
        "file_path": <local path or null on failure>,
        "error":  <str error message, only on failure>,
    }

CSV serialization joins ``tags`` with "|" and uses a stable column order
(preferred fields first, then alphabetical).
"""

from __future__ import annotations

import enum
import os
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from pustaka.io import stable_field_order, write_csv, write_json


class Status(str, enum.Enum):
    DOWNLOADED = "downloaded"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass
class BookRecord:
    """One row in a download manifest."""

    slug: str
    title: str = ""
    author: str = ""
    status: Status = Status.FAILED
    file_path: Optional[str] = None
    source_url: Optional[str] = None
    error: str = ""
    # Extra fields can be added by per-source scrapers (year, subject, etc.).
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {"slug": self.slug, "status": self.status.value}
        d.update(self.extra)
        d["title"] = self.title
        d["author"] = self.author
        d["file_path"] = self.file_path
        d["source_url"] = self.source_url
        if self.error:
            d["error"] = self.error
        return d


# Common CSV field order shared by every manifest writer.
DEFAULT_MANIFEST_FIELDS: Sequence[str] = (
    "slug",
    "title",
    "author",
    "status",
    "file_path",
    "source_url",
    "error",
)


def write_manifest(
    records: Sequence[BookRecord],
    *,
    out_dir: str,
    json_name: str = "books_manifest.json",
    csv_name: str = "books_manifest.csv",
    preferred_fields: Sequence[str] = DEFAULT_MANIFEST_FIELDS,
) -> None:
    """Write a manifest in both JSON and CSV form.

    The CSV column order is the union of (preferred_fields, *all keys sorted*).
    ``tags`` lists are joined with "|" so they survive the CSV round-trip.
    """
    os.makedirs(out_dir, exist_ok=True)
    rows = [_record_to_csv_row(r, preferred_fields) for r in records]
    write_json(
        os.path.join(out_dir, json_name),
        [r.to_dict() if hasattr(r, "to_dict") else r for r in records],
    )
    fields = stable_field_order(rows, preferred=preferred_fields)
    write_csv(os.path.join(out_dir, csv_name), rows, fieldnames=fields)


def _record_to_csv_row(r: BookRecord, _preferred: Sequence[str]) -> Dict[str, Any]:
    row = r.to_dict()
    tags = row.get("tags")
    if isinstance(tags, list):
        row["tags"] = "|".join(str(t) for t in tags if t)
    elif tags is None:
        row.pop("tags", None)
    return row
