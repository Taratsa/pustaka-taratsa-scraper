#!/usr/bin/env python3
"""Post-batch near-duplicate scan for the YPKP uploads.

The upload-time check API only catches exact-title matches. This walks the
public search (works logged out) for each uploaded title, collects the
/book/<id>/ links it returns, and flags any record whose normalized title is
>= 0.70 similar to ours, excluding our own book id.

Usage: scan_ypkp_dupes.py [--limit N] [--since ID]
Output: output/19651966perpustakaanonline/dupe_scan.json
"""
from __future__ import annotations

import argparse
import difflib
import html
import json
import os
import re
import sys
import time
import unicodedata

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output", "19651966perpustakaanonline")
LOG = os.path.join(OUT, "upload_log.jsonl")
REPORT = os.path.join(OUT, "dupe_scan.json")
BASE = "https://old-pustaka.taratsa.id"
UA = "Hermes-Upload/1.0"


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", " ", s.casefold())
    return re.sub(r"\s+", " ", s).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--min-ratio", type=float, default=0.70)
    a = ap.parse_args()

    rows = [json.loads(l) for l in open(LOG, encoding="utf-8") if l.strip()]
    latest: dict[int, dict] = {}
    for r in rows:
        latest[r["source_id"]] = r
    books = [r for r in latest.values() if r.get("status") in ("uploaded", "unverified")
             and r.get("book_id")]
    if a.limit:
        books = books[: a.limit]
    s = requests.Session()
    s.headers["User-Agent"] = UA
    flags, checked = [], 0
    for b in books:
        q = b["title"]
        try:
            r = s.get(f"{BASE}/search", params={"query": q}, timeout=40)
        except requests.RequestException:
            time.sleep(2)
            continue
        if r.status_code != 200:
            time.sleep(1)
            continue
        hits = []
        for m in re.finditer(r'<a href="/book/(\d+)/?"[^>]*>(.*?)</a>', r.text, re.S):
            bid, label = int(m.group(1)), html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
            if label:
                hits.append((bid, label))
        seen = {}
        for bid, label in hits:
            seen.setdefault(bid, label)
        for bid, label in seen.items():
            if bid == int(b["book_id"]):
                continue
            ratio = difflib.SequenceMatcher(None, norm(q), norm(label)).ratio()
            if ratio >= a.min_ratio:
                flags.append({"source_id": b["source_id"], "our_book": b["book_id"],
                              "title": q, "match_book": bid, "match_title": label,
                              "ratio": round(ratio, 3)})
        checked += 1
        if checked % 50 == 0:
            print(f"  scanned {checked}/{len(books)}; flags {len(flags)}", flush=True)
        time.sleep(0.3)
    json.dump(flags, open(REPORT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"scanned {checked}; near-duplicate flags {len(flags)}")
    for f in flags[:25]:
        print(f"  {f['source_id']}: {f['title'][:55]!r} ~ book {f['match_book']} "
              f"{f['match_title'][:45]!r} ({f['ratio']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
