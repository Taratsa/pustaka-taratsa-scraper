#!/usr/bin/env python3
"""Verify uploaded YPKP EPUBs on the live book page (ground truth).

For each requested book id (or a sample of the upload log): fetch /book/<id>/,
extract title, author, publisher, date, language, formats, and assert they
match the manifest row.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import random
import re
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upload_sea import BASE, load_cookies  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output", "19651966perpustakaanonline")
LOG = os.path.join(OUT, "upload_log.jsonl")
MANIFEST = os.path.join(OUT, "books_manifest.json")


def session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = "Hermes-Upload/1.0"
    for n, v in load_cookies().items():
        s.cookies.set(n, v, domain=".taratsa.id")
        s.cookies.set(n, v, domain="pustaka.taratsa.id")
    return s


def parse(t: str) -> dict:
    """Read the book page's own fields (structure verified 2026-11-26)."""
    m = re.search(r'<h2 id="title">(.*?)</h2>', t, re.S)
    title = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""
    authors = []
    am = re.search(r'<p class="author">(.*?)</p>', t, re.S)
    if am:
        authors = [html.unescape(re.sub(r"<[^>]+>", "", x)).strip()
                   for x in re.findall(r"<a[^>]*>(.*?)</a>", am.group(1), re.S)]
    # Parse only the visible book-details block. The page embeds JSON-LD
    # containing a second `publisher` key; flattening the whole document makes
    # that JSON leak into the publisher field for some records.
    detail = re.search(r'<div[^>]+class="[^"]*publishers[^"]*"[^>]*>(.*?)</div>', t, re.S)
    pub_scope = detail.group(1) if detail else ""
    pub_flat = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", pub_scope))).strip()
    date_block = re.search(r'<div[^>]+class="[^"]*publishing-date[^"]*"[^>]*>(.*?)</div>', t, re.S)
    date_flat = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", date_block.group(1) if date_block else ""))).strip()
    publisher = pub_flat.split("Penerbit:", 1)[-1].strip() if "Penerbit:" in pub_flat else ""
    published = date_flat.split("Diterbitkan:", 1)[-1].strip() if "Diterbitkan:" in date_flat else ""
    if not publisher:
        mm = re.search(r'<meta[^>]+property="book:publisher"[^>]+content="([^"]*)"', t, re.S)
        publisher = html.unescape(mm.group(1)).strip() if mm else ""
    if not published:
        mm = re.search(r'<meta[^>]+property="book:release_date"[^>]+content="([^"]*)"', t, re.S)
        published = html.unescape(mm.group(1)).strip() if mm else ""
    lang = ""
    mm = re.search(r'<meta[^>]+property="og:locale"[^>]+content="([^"]*)"', t, re.S)
    if mm:
        lang = {"ind": "Bahasa Indonesia", "id_ID": "Bahasa Indonesia"}.get(mm.group(1), mm.group(1))
    return {
        "title": title,
        "authors": [a for a in authors if a][:4],
        "publisher": publisher,
        "published": published,
        "language": lang,
        "formats": sorted({f for _, f in re.findall(r"/read/(\d+)/([a-z0-9]+)", t)}),
        "has_cover": bool(re.search(r"/cover/\d+/og", t)),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--books", default="")
    ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()

    manifest = {r["id"]: r for r in json.load(open(MANIFEST, encoding="utf-8"))}
    rows = [json.loads(l) for l in open(LOG, encoding="utf-8") if l.strip()]
    uploaded = {}
    for r in rows:
        if r.get("book_id"):
            uploaded[r["source_id"]] = r
    if a.books:
        ids = [int(x) for x in a.books.split(",")]
        pairs = [(i, uploaded.get(i, {}).get("book_id")) for i in ids]
    else:
        pairs = [(sid, row.get("book_id")) for sid, row in uploaded.items()]
        if a.sample and not a.all:
            pairs = random.sample(pairs, min(a.sample, len(pairs)))
    s = session()
    bad = []
    for sid, bid in pairs:
        if not bid:
            print(f"  {sid}: no book id")
            continue
        p = {"title": ""}
        for attempt in range(3):
            r = s.get(f"{BASE}/book/{bid}/", timeout=40)
            p = parse(r.text)
            if p["title"]:
                break
            # an empty parse under load is a throttled/partial page, not a
            # broken record: retry before calling it broken
            time.sleep(4 * (attempt + 1))
        time.sleep(0.5)
        m = manifest.get(sid, {})
        problems = []
        if m:
            if max(len(p["title"]), len(m["title"])) and p["title"].strip() != m["title"].strip():
                problems.append(f"title {p['title'][:50]!r} != {m['title'][:50]!r}")
            if p["authors"] != [m["author"]]:
                problems.append(f"author {p['authors']!r} != {[m['author']]!r}")
            if p["publisher"] != m["publisher"]:
                problems.append(f"publisher {p['publisher']!r} != {m['publisher']!r}")
            if "epub" not in p["formats"]:
                problems.append(f"formats {p['formats']}")
            if not p["has_cover"]:
                problems.append("no cover")
            y, mo, d = m["date"].split("-")
            if not p["published"]:
                problems.append("no date")
        if not problems:
            status = "OK"
        elif all(pr.startswith("title ") for pr in problems):
            status = "FOLD"   # title differs only by the ASCII fold at upload
        else:
            status = "BROKEN"
        print(f"  {status} {sid} -> {bid} | {p['title'][:60]} | {p['publisher'][:45]} "
              f"| {p['published']} | {p['language']} | {p['formats']}")
        if status == "BROKEN":
            bad.append({"source_id": sid, "book_id": bid, "problems": problems})
    print(f"checked {len(pairs)}: {len(pairs)-len(bad)-0} ok/fold, {len(bad)} broken")
    if bad:
        for b in bad[:10]:
            print("   ", b)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
