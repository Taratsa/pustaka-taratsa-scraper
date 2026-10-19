"""Re-embed corrected metadata across EVERY downloaded file.

Source of truth:
  files_manifest.json : one row per item (archive_identifier, file_path)
  books.json          : identifier -> subjects / creator / date / description

Mapping written into the file:
  /Subject      <- item subjects        (Calibre-Web imports this as TAGS)
  /Keywords     <- build_tags(item)     (same, minus archive.org house noise)
  dc:description<- item description     (Calibre-Web book blurb)

Also emits live_repair_manifest.json for records already uploaded with the
old description-as-Subject metadata.
"""
from __future__ import annotations

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scrape_arsip_bawah_tanah._download import _build_subject_string, _embed_pdf
from scrape_arsip_bawah_tanah._output import build_tags

CORPORA = [
    ("arsip_bawah_tanah", "output/arsip_bawah_tanah", "Arsip Bawah Tanah"),
    ("bebaskanbuku", "output/bebaskanbuku", "Bebaskan Buku"),
]


def load_json_rows(path: str) -> list:
    if not os.path.exists(path):
        return []
    data = json.load(open(path, encoding="utf-8"))
    rows = data.get("books", data) if isinstance(data, dict) else data
    if isinstance(rows, dict):                      # files manifest wrapper
        rows = rows.get("manifest", [])
    return rows or []


def load_log(path: str) -> dict:
    out = {}
    if not os.path.exists(path):
        return out
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        out[rec.get("slug")] = rec
    return out


def main() -> int:
    repair = []
    for label, base, publisher in CORPORA:
        books = {r.get("archive_identifier"): r
                 for r in load_json_rows(os.path.join(base, "books.json"))}
        manifest = load_json_rows(os.path.join(base, "files", "files_manifest.json"))
        catalog = load_json_rows(os.path.join(base, "upload_books.json"))
        log = load_log(os.path.join(base, "upload_log.jsonl"))

        done = skipped = 0
        for mrow in manifest:
            ident = mrow.get("archive_identifier")
            path = mrow.get("file_path")
            row = books.get(ident)
            if not (row and path and os.path.exists(path) and path.lower().endswith(".pdf")):
                skipped += 1
                continue
            subject = _build_subject_string(
                subjects=row.get("subject") or [],
                creator=row.get("creator") or "",
                date=row.get("date") or "",
                title=row.get("title") or "",
            )
            _embed_pdf(
                path,
                title=row.get("title") or "",
                author=row.get("creator") or "",
                publisher=publisher,
                date=row.get("date") or "",
                subject=subject,
                keywords=", ".join(build_tags(row)),
                description=row.get("description") or "",
            )
            done += 1
        print(f"{label}: re-embedded={done} skipped={skipped}")

        # repair manifest: only records actually uploaded
        by_key = {e.get("key"): e for e in catalog}
        for key, rec in log.items():
            if rec.get("status") != "uploaded":
                continue
            entry = by_key.get(key) or {}
            ident = entry.get("identifier")
            row = books.get(ident) or {}
            m = re.search(r"/book/(\d+)/", str(rec.get("location") or ""))
            repair.append({
                "corpus": label,
                "book_id": int(m.group(1)) if m else None,
                "location": rec.get("location"),
                "slug": key,
                "identifier": ident,
                "title": row.get("title") or entry.get("title"),
                "correct_tags": build_tags(row) if row else [],
            })

    out = "/home/xx/.hermes/cache/scratch/live_repair_manifest.json"
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(repair, fh, ensure_ascii=False, indent=1)
    print(f"repair manifest: {out} ({len(repair)} records)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
