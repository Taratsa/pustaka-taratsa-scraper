"""Re-embed corrected metadata and build a repair manifest for live records.

Mapping used:
  upload_books.json : key (basename) -> identifier, file_path, title
  upload_log.jsonl  : key -> status + /book/<id>/ location
  books.json        : identifier -> subjects, creator, date, description

Writes live_repair_manifest.json listing every uploaded book and the tag
list it SHOULD carry (Calibre-Web imports /Subject as tags, so the old
description-as-Subject embedding left paragraph fragments in the tag
list).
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
        out[rec.get("slug")] = rec        # last record wins
    return out


def main() -> int:
    repair = []
    for label, base, publisher in CORPORA:
        books_by_ident = {r.get("archive_identifier"): r
                          for r in load_json_rows(os.path.join(base, "books.json"))}
        catalog = load_json_rows(os.path.join(base, "upload_books.json"))
        log = load_log(os.path.join(base, "upload_log.jsonl"))

        uploaded = 0
        reembedded = 0
        for entry in catalog:
            key = entry.get("key")
            rec = log.get(key)
            if not rec or rec.get("status") != "uploaded":
                continue
            uploaded += 1
            ident = entry.get("identifier")
            row = books_by_ident.get(ident)

            m = re.search(r"/book/(\d+)/", str(rec.get("location") or ""))
            book_id = int(m.group(1)) if m else None
            tags = build_tags(row) if row else []
            repair.append({
                "corpus": label,
                "book_id": book_id,
                "location": rec.get("location"),
                "slug": key,
                "identifier": ident,
                "title": (row or {}).get("title") or entry.get("title"),
                "correct_tags": tags,
            })

            path = entry.get("file_path")
            if not (row and path and os.path.exists(path) and path.lower().endswith(".pdf")):
                continue
            subject = _build_subject_string(
                subjects=row.get("subject") or [],
                creator=row.get("creator") or "",
                date=row.get("date") or "",
            )
            _embed_pdf(
                path,
                title=row.get("title") or "",
                author=row.get("creator") or "",
                publisher=publisher,
                date=row.get("date") or "",
                subject=subject,
                keywords=", ".join(tags),
                description=row.get("description") or "",
            )
            reembedded += 1

        print(f"{label}: uploaded={uploaded} re-embedded={reembedded}")

    out = "/home/xx/.hermes/cache/scratch/live_repair_manifest.json"
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(repair, fh, ensure_ascii=False, indent=1)
    print(f"repair manifest: {out} ({len(repair)} records)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
