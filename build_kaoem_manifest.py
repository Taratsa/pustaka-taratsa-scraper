#!/usr/bin/env python3
"""Build the Kaoem Telapak upload manifest with complete metadata.

Reads   output/kaoemtelapak_publications/{listing,details}.jsonl
        output/kaoemtelapak_publications/files/download_manifest.jsonl
Writes  output/kaoemtelapak_publications/manifest.jsonl
        output/kaoemtelapak_publications/manifest_audit.json

Metadata rules
  author    = "Kaoem Telapak"  (collective imprint; the site credits no
              individual author and internal PDF docinfo is layout credit)
  publisher = "Kaoem Telapak"  (publisher of record; footer © Kaoem Telapak)
  rights    = CC BY 4.0 site-wide default, per footer licence statement
  date      = full date from the record's datePublished when present
  language  = ind when the attachment language includes Bahasa Indonesia,
              eng when English only
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pikepdf

OUT = Path(__file__).resolve().parent / "output" / "kaoemtelapak_publications"
SITE = "Kaoem Telapak"
RIGHTS = (
    "Creative Commons Attribution 4.0 International (CC BY 4.0) — "
    "Kaoem Telapak site licence; attribution to Kaoem Telapak required"
)
AUTHOR = "Kaoem Telapak"
PUBLISHER = "Kaoem Telapak"


def clean(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "").replace("\xa0", " ")).strip()


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def language_of(values: list[str]) -> str:
    blob = " ".join(values).lower()
    if "bahasa indonesia" in blob or "indonesian" in blob:
        return "ind"
    if "english" in blob or "inggris" in blob:
        return "eng"
    return "ind"


def main() -> int:
    listing = {r["source_id"]: r for r in load_jsonl(OUT / "listing.jsonl")}
    details = {r["source_id"]: r for r in load_jsonl(OUT / "details.jsonl")}
    downloads = {r["source_id"]: r for r in load_jsonl(OUT / "files" / "download_manifest.jsonl")}
    if not listing or not details:
        raise SystemExit("listing/details missing")

    # Case-insensitive title collision audit inside this batch.
    seen: dict[str, str] = {}
    rows: list[dict[str, Any]] = []
    for sid, card in listing.items():
        det = details.get(sid, {})
        dl = downloads.get(sid, {})
        title = clean(det.get("title") or card.get("title"))
        date_iso = clean(det.get("date"))
        key = re.sub(r"\s+", " ", title).casefold()
        if key and key in seen:
            title = f"{title} ({date_iso or sid})"
            key = title.casefold()
        seen[key] = sid

        cats = det.get("categories") or [c.strip() for c in clean(card.get("categories")).split(",") if c.strip()]
        tags = det.get("tags") or []
        lang_sources = [card.get("attachment_language", "")] + [clean(x) for x in cats]
        pdf_urls = det.get("pdf_urls") or []
        path = Path(dl.get("path", "")) if dl.get("path") else None
        pages = None
        size = None
        sha = None
        if path and path.exists():
            size = path.stat().st_size
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            try:
                with pikepdf.open(path) as pdf:
                    pages = len(pdf.pages)
            except Exception:  # noqa: BLE001
                pages = None

        description = clean(det.get("description")) or clean(card.get("excerpt"))
        row = {
            "source_id": sid,
            "source_url": card.get("url"),
            "original_title": title,
            "upload_title": title,
            "author": AUTHOR,
            "publisher": PUBLISHER,
            "date": date_iso,
            "source_date": clean(det.get("source_date")),
            "language": language_of(lang_sources),
            "attachment_language": clean(card.get("attachment_language")),
            "description": description,
            "rights": RIGHTS,
            "categories": cats,
            "tags": tags,
            "campaign": clean(card.get("campaign")),
            "keywords": "; ".join([*cats, *tags, clean(card.get("campaign"))]),
            "pdf_url": pdf_urls[0] if pdf_urls else "",
            "all_pdf_urls": pdf_urls,
            "featured_image": det.get("featured_image") or card.get("image"),
            "local_path": str(path) if path else "",
            "download_status": dl.get("status", "missing"),
            "bytes": size,
            "pages": pages,
            "sha256": sha,
        }
        required = ["source_id", "source_url", "upload_title", "author", "publisher", "date",
                    "language", "description", "rights", "pdf_url", "local_path", "pages", "sha256"]
        missing = [f for f in required if not row.get(f)]
        row["metadata_complete"] = not missing
        row["missing_fields"] = missing
        rows.append(row)

    (OUT / "manifest.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    status = Counter(r["download_status"] for r in rows)
    audit = {
        "records": len(rows),
        "download_status": dict(status),
        "metadata_complete": sum(r["metadata_complete"] for r in rows),
        "incomplete": [{"source_id": r["source_id"], "missing": r["missing_fields"],
                        "title": r["original_title"]} for r in rows if not r["metadata_complete"]],
        "missing_date": [r["source_id"] for r in rows if not r["date"]],
        "missing_pdf": [r["source_id"] for r in rows if not r["pdf_url"]],
        "missing_description": [r["source_id"] for r in rows if not r["description"]],
        "duplicate_titles": [t for t, n in Counter(r["upload_title"].casefold() for r in rows).items() if n > 1],
        "languages": dict(Counter(r["language"] for r in rows)),
        "years": dict(sorted(Counter(r["date"][:4] for r in rows).items())),
    }
    (OUT / "manifest_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
