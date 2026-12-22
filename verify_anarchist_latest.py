#!/usr/bin/env python3
"""Re-verify every uploaded id.anarchistlibraries.net book on the live site."""
from __future__ import annotations

import html
import json
import os
import re
import sys
import time
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upload_anarchist_latest import CANON, OUT, fold, session  # noqa: E402

LOG = os.path.join(OUT, "upload_log.jsonl")
VERIFY = os.path.join(OUT, "verify.json")


PUNCT = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
         "\u2013": "-", "\u2014": "-", "\u2026": "...", "\u00a0": " "}


def norm(v: str) -> str:
    v = html.unescape(v or "")
    for a, b in PUNCT.items():
        v = v.replace(a, b)
    v = unicodedata.normalize("NFKD", v)
    v = "".join(c for c in v if not unicodedata.combining(c))
    v = re.sub(r"[^0-9a-zA-Z]+", " ", v)
    return re.sub(r"\s+", " ", v).strip().lower()


def names(v: str) -> set[str]:
    parts = re.split(r",|&|\bdan\b|\band\b", html.unescape(v or ""))
    return {norm(p) for p in parts if norm(p)}


def check(s, bid: int, row: dict) -> list[str]:
    r = None
    for _ in range(5):
        r = s.get(f"{CANON}/book/{bid}/", timeout=60, allow_redirects=True)
        if r.status_code == 200:
            break
        time.sleep(12)
    if r is None or r.status_code != 200:
        return [f"http {r.status_code if r is not None else 'none'}"]
    t = r.text
    problems = []
    tm = re.search(r'<h2 id="title">(.*?)</h2>|<h1[^>]*>(.*?)</h1>', t, re.S)
    live = html.unescape(re.sub(r"<[^>]+>", "", (tm.group(1) or tm.group(2)) if tm else "")).strip()
    if norm(live) != norm(row["title"]):
        problems.append(f"title {live!r} != {row['title']!r}")
    authors = re.findall(r'<meta property="book:author" content="([^"]*)"', t)
    want = names(row["author"])
    blob = norm(" ".join(authors))
    if not want or not all(w in blob for w in want):
        problems.append(f"author {authors} != {row['author']!r}")
    pm = re.search(r'<meta property="book:publisher" content="([^"]*)"', t)
    if not pm or norm(pm.group(1)) != norm(row["publisher"]):
        problems.append(f"publisher {pm.group(1) if pm else None!r} != {row['publisher']!r}")
    if "epub" not in re.findall(r"/read/\d+/([a-z0-9]+)", t):
        problems.append("epub missing")
    return problems


def main() -> int:
    manifest = {r["slug"]: r for r in json.load(open(os.path.join(OUT, "manifest.json"), encoding="utf-8"))}
    rows, seen = [], set()
    for line in open(LOG, encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if r.get("book_id") and r["slug"] not in seen:
            seen.add(r["slug"])
            rows.append(r)
    s = session()
    out, bad = [], []
    for i, r in enumerate(rows, 1):
        row = manifest.get(r["slug"], r)
        problems = check(s, int(r["book_id"]), row)
        rec = {"slug": r["slug"], "book_id": int(r["book_id"]), "title": row["title"],
               "status": "ok" if not problems else "broken", "problems": problems}
        out.append(rec)
        if problems:
            bad.append(rec)
        print(f"{i}/{len(rows)} {r['book_id']} {rec['status']} {problems}", flush=True)
        time.sleep(1.5)
    json.dump(out, open(VERIFY, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"checked {len(out)}: {sum(1 for x in out if x['status']=='ok')} ok, {len(bad)} broken")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
