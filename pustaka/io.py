"""I/O and pure-string helpers used across the scrapers.

Everything in this module is pure (no I/O, no network, no globals) except the
two file-writer functions at the bottom (`write_json`, `write_csv`).
"""

from __future__ import annotations

import csv
import json
import os
import re
from typing import Any, Iterable, List, Optional, Sequence

# ----- string helpers --------------------------------------------------------


def slugify(s: str, *, max_len: int = 80) -> str:
    """Lowercase, ASCII-only, dash-joined slug.

    - Strips leading/trailing whitespace.
    - Replaces every run of non-[a-z0-9] characters with a single "-".
    - Trims leading/trailing dashes.
    - Truncates to ``max_len`` (and re-trims a trailing dash).
    - Returns "book" for any input that produces an empty result.
    """
    s = s.strip().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = s.strip("-")
    if len(s) > max_len:
        s = s[:max_len].rstrip("-")
    return s or "book"


def guess_extension(content_type: Optional[str]) -> str:
    """Map an HTTP Content-Type header to a sensible file extension.

    Returns "img" as a catch-all for binary blobs of unknown type, and
    "img" / "html" for empty / unrecognized values.
    """
    if not content_type:
        return "img"
    content_type = content_type.split(";")[0].strip().lower()
    if content_type in ("application/pdf", "application/x-pdf"):
        return "pdf"
    if content_type in ("text/html", "application/xhtml+xml"):
        return "html"
    if content_type in ("image/jpeg", "image/jpg"):
        return "jpg"
    if content_type == "image/png":
        return "png"
    if content_type == "image/gif":
        return "gif"
    if content_type == "image/webp":
        return "webp"
    if content_type == "image/svg+xml":
        return "svg"
    return "img"


# Patterns for Google Drive file URLs.
_GDRIVE_URL_PATTERNS = (
    r"drive\.google\.com\/file\/d\/([A-Za-z0-9_-]+)",
    r"drive\.google\.com\/open\?id=([A-Za-z0-9_-]+)",
    r"drive\.google\.com\/uc\?id=([A-Za-z0-9_-]+)",
)
_GDRIVE_RES = tuple(re.compile(p) for p in _GDRIVE_URL_PATTERNS)


def extract_google_drive_file_id(url: str) -> Optional[str]:
    """Return the Drive file id from a common Drive URL, or None.

    Note: we deliberately iterate over the patterns one at a time rather
    than combining them with ``|``. With a single alternation regex,
    ``re.search`` returns the first *alternative* that matches, but only
    fills the corresponding group — so if the second alternative matches
    the URL, ``m.group(1)`` is still None.
    """
    if not url:
        return None
    for r in _GDRIVE_RES:
        m = r.search(url)
        if m:
            return m.group(1)
    return None


_FILENAME_RE = re.compile(
    r'filename\*?=(?:UTF-8\'\')?"?([^\";]+)"?', flags=re.IGNORECASE
)


def try_filename_from_content_disposition(
    content_disposition: Optional[str],
) -> Optional[str]:
    """Extract a sane filename from a Content-Disposition header.

    - Returns the basename only (no path traversal).
    - Returns None if no usable filename is present.
    """
    if not content_disposition:
        return None
    m = _FILENAME_RE.search(content_disposition)
    if not m:
        return None
    name = m.group(1).strip()
    name = name.replace("\\", "/").split("/")[-1]
    return name or None


# ----- file writers ----------------------------------------------------------


def write_json(path: str, payload: Any) -> None:
    """Write ``payload`` as pretty-printed UTF-8 JSON."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def write_csv(
    path: str,
    rows: Iterable[dict],
    *,
    fieldnames: Sequence[str],
) -> None:
    """Write ``rows`` as a UTF-8 CSV with a fixed column order.

    Extra keys present in a row but not in ``fieldnames`` are ignored.
    """
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(fieldnames), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def stable_field_order(rows: Iterable[dict], *, preferred: Sequence[str]) -> List[str]:
    """Compute a stable column order: preferred first (intersected), then the
    remaining keys sorted alphabetically.
    """
    seen: set[str] = set()
    for r in rows:
        seen.update(r.keys())
    return [k for k in preferred if k in seen] + sorted(seen - set(preferred))
