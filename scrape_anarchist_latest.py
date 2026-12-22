#!/usr/bin/env python3
"""Scrape the new id.anarchistlibraries.net entries and check them against Taratsa."""
from __future__ import annotations

import html
import json
import os
import re
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output", "anarchist_latest")
UA = "Hermes-Upload/1.0"
BASE = "https://id.anarchistlibraries.net"


def get(url: str, timeout: int = 120) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def strip(s: str) -> str:
    s = re.sub(r"<br\s*/?>", " ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def block(t: str, id_: str) -> str:
    m = re.search(r'<div id="%s">(.*?)</div>' % id_, t, re.S)
    if not m:
        return ""
    return re.sub(r'<span[^>]*id="[^"]*-label"[^>]*>.*?</span>', "", m.group(1), flags=re.S)


def anchors(b: str) -> str:
    return ", ".join(a for a in (strip(x) for x in re.findall(r"<a[^>]*>(.*?)</a>", b, re.S)) if a)


def parse(slug: str, t: str) -> dict:
    m = re.search(r'<div id="texttitle">(.*?)</div>', t, re.S)
    if not m:
        m = re.search(r'<h1[^>]*id="text-title"[^>]*>(.*?)</h1>', t, re.S)
    title = re.sub(r"^Title:\s*", "", strip(m.group(1))) if m else ""
    src = block(t, "preamblesrc")
    sm = re.search(r'<a[^>]*href="([^"]+)"', src)
    pub = re.search(r'<div id="publicationdates">(.*?)</div>', t, re.S)
    pubdate = strip(re.sub(r'<span[^>]*id="[^-"]*-label"[^>]*>.*?</span>', "", pub.group(1), flags=re.S)) if pub else ""
    return {
        "slug": slug,
        "title": title,
        "authors": anchors(block(t, "authors")),
        "publication": anchors(block(t, "publications")),
        "language": anchors(block(t, "languages")),
        "topics": anchors(block(t, "topics")),
        "notes": strip(block(t, "preamblenotes")),
        "pubdate": pubdate,
        "source_url": sm.group(1) if sm else "",
        "source_note": strip(re.sub(r"<a[^>]*>.*?</a>", "", src, flags=re.S)),
    }


def main() -> int:
    os.makedirs(os.path.join(OUT, "detail"), exist_ok=True)
    now = [ln.strip() for ln in open(os.path.join(OUT, "sitemap_now.txt"), encoding="utf-8") if ln.strip()]
    old = [ln.strip() for ln in open(os.path.join(HERE, "output", "anarchist_id_new", "sitemap.txt"), encoding="utf-8") if ln.strip()]

    def slug(u: str) -> str:
        m = re.search(r"/library/([^/\s]+)", u)
        return m.group(1) if m else ""

    oldset = {slug(u) for u in old}
    new = [s for s in (slug(u) for u in now) if s and s not in oldset]
    print("new slugs", len(new), flush=True)

    rows = []
    for i, s in enumerate(new, 1):
        p = os.path.join(OUT, "detail", f"{s}.html")
        if not os.path.exists(p):
            try:
                open(p, "w", encoding="utf-8").write(get(f"{BASE}/library/{s}"))
            except Exception as exc:  # noqa: BLE001
                print("fetch fail", s, exc, flush=True)
                continue
            time.sleep(1.2)
        row = parse(s, open(p, encoding="utf-8", errors="replace").read())
        rows.append(row)
        print(f"{i}/{len(new)} {s[:60]} | {row['title'][:50]} | {row['pubdate']}", flush=True)

    json.dump(rows, open(os.path.join(OUT, "details.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("parsed", len(rows), "no title", sum(1 for r in rows if not r["title"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
