#!/usr/bin/env python3
"""Match the ypkp1965.org article titles against the local Taratsa OPDS index.

Exact matching only (full title, catalogue-main-title, source-main-title), as
in the upload skill's opds-catalogue-index reference. Output:
output/ypkp_1965/dupe_check.json with one row per article.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output", "19651966perpustakaanonline")
INDEX = os.path.join(HERE, "output", "taratsa_opds_index.jsonl")
MANIFEST = os.path.join(OUT, "books_manifest.json")
REPORT = os.path.join(OUT, "dupe_check.json")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"&", " and ", s.casefold())
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def main_title(s: str) -> str:
    return re.split(r"\s+[:;]\s+|\s+/\s+", s or "", maxsplit=1)[0].strip()


def main() -> int:
    rows = [json.loads(l) for l in open(INDEX, encoding="utf-8") if l.strip()]
    idx, idx_main = {}, {}
    for r in rows:
        idx.setdefault(norm(r["title"]), r)
        idx_main.setdefault(norm(main_title(r["title"])), r)
    print(f"index: {len(rows)} books, {len(idx)} distinct titles")

    books = json.load(open(MANIFEST, encoding="utf-8"))
    out = []
    hits = 0
    for b in books:
        t = b["title"]
        hit, how = None, None
        if norm(t) in idx:
            hit, how = idx[norm(t)], "full"
        elif norm(main_title(t)) in idx_main:
            hit, how = idx_main[norm(main_title(t))], "main-in-catalogue"
        elif norm(main_title(t)) in idx:
            hit, how = idx[norm(main_title(t))], "main-in-source"
        if hit:
            hits += 1
        out.append({"source_id": b["id"], "title": t,
                    "on_taratsa": bool(hit), "how": how,
                    "match": ({"book_id": hit["id"], "title": hit["title"],
                               "formats": hit["formats"]} if hit else None)})
    json.dump(out, open(REPORT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"matched {hits}/{len(books)} by exact title")
    for r in out:
        if r["on_taratsa"]:
            print(f"  {r['source_id']}: {r['title'][:60]!r} -> book {r['match']['book_id']}"
                  f" [{r['how']}] formats={r['match']['formats']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
