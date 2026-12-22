#!/usr/bin/env python3
"""Audit the Kaoem Telapak scrape, download, metadata and duplicate state."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pikepdf

OUT = Path(__file__).resolve().parent / "output" / "kaoemtelapak_publications"


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def main() -> int:
    listing = load_jsonl(OUT / "listing.jsonl")
    details = load_jsonl(OUT / "details.jsonl")
    downloads = load_jsonl(OUT / "files" / "download_manifest.jsonl")
    manifest = load_jsonl(OUT / "manifest.jsonl")
    prepared = load_jsonl(OUT / "prepare_manifest.jsonl")
    dupes = load_jsonl(OUT / "duplicate_check.jsonl")

    prep_by_id = {r["source_id"]: r for r in prepared if r.get("status") == "prepared"}
    bad_meta: list[dict[str, Any]] = []
    page_mismatch: list[str] = []
    over_cap: list[str] = []
    for row in manifest:
        sid = row["source_id"]
        p = prep_by_id.get(sid)
        if not p:
            continue
        path = Path(p["path"])
        if path.stat().st_size > 30_000_000:
            over_cap.append(sid)
        try:
            with pikepdf.open(path) as pdf:
                pages = len(pdf.pages)
                with pdf.open_metadata() as meta:
                    got = {
                        "title": str(meta.get("dc:title") or ""),
                        "author": " ".join(meta.get("dc:creator") or []),
                        "publisher": " ".join(meta.get("dc:publisher") or []),
                        "date": str(meta.get("dc:date") or ""),
                        "language": " ".join(meta.get("dc:language") or []),
                        "rights": str(meta.get("dc:rights") or ""),
                    }
        except Exception as exc:  # noqa: BLE001
            bad_meta.append({"source_id": sid, "error": repr(exc)})
            continue
        if pages != row.get("pages"):
            page_mismatch.append(sid)
        problems = []
        if not got["title"]:
            problems.append("title")
        if not got["author"]:
            problems.append("author")
        if not got["publisher"]:
            problems.append("publisher")
        if not got["date"]:
            problems.append("date")
        if not got["language"]:
            problems.append("language")
        if not got["rights"]:
            problems.append("rights")
        if problems:
            bad_meta.append({"source_id": sid, "missing": problems, "got": got})

    exact_dupes = [
        {"source_id": r["source_id"], "title": r["title"], "checks": r["checks"]}
        for r in dupes
        if any((v or {}).get("exact_match") for v in r.get("checks", {}).values())
    ]
    audit = {
        "listing_records": len(listing),
        "detail_records": len(details),
        "download_status": dict(Counter(r.get("status") for r in downloads)),
        "manifest_records": len(manifest),
        "manifest_complete": sum(bool(r.get("metadata_complete")) for r in manifest),
        "incomplete_records": [r["source_id"] for r in manifest if not r.get("metadata_complete")],
        "prepared_records": len(prep_by_id),
        "prepare_failed": [r for r in prepared if r.get("status") not in ("prepared",)],
        "page_mismatch": page_mismatch,
        "over_30mb": over_cap,
        "metadata_defects": bad_meta,
        "languages": dict(Counter(r.get("language") for r in manifest)),
        "years": dict(sorted(Counter((r.get("date") or "")[:4] for r in manifest).items())),
        "duplicate_checked": len(dupes),
        "exact_duplicates": exact_dupes,
        "total_source_bytes": sum(r.get("bytes") or 0 for r in manifest),
        "total_prepared_bytes": sum(r.get("prepared_bytes") or 0 for r in prepared if r.get("status") == "prepared"),
    }
    (OUT / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
