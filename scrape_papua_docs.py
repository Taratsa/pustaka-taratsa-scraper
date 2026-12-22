#!/usr/bin/env python3
"""Enumerate the readable documents of papua.logosid.app (akses=baca).

Listing facets: baca=1,012, tautan=299, katalog=7. Only `baca` rows have a
hosted PDF (pdfpapua.logosid.app/doc/<ID>.pdf), so this collects that set.
robots.txt allows `/` for `*` (only /e and /admin are disallowed).
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

OUT = Path("output/papua_logosid")
OUT.mkdir(parents=True, exist_ok=True)
MANIFEST = OUT / "docs.jsonl"
BASE = "https://papua.logosid.app"
UA = "PustakaTaratsa-Archiver/1.0 (+https://pustaka.taratsa.id; non-commercial digital library)"


def session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = UA
    return s


def main() -> None:
    limit_pages = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    s = session()
    seen: dict[str, dict] = {}
    if MANIFEST.exists():
        for line in MANIFEST.open(encoding="utf-8"):
            row = json.loads(line)
            seen[row["id"]] = row
    page = 1
    while True:
        if limit_pages and page > limit_pages:
            break
        r = s.get(f"{BASE}/dokumen", params={"akses": "baca", "hal": page}, timeout=90)
        if r.status_code != 200:
            print(f"page {page}: HTTP {r.status_code}", flush=True)
            break
        soup = BeautifulSoup(r.text, "html.parser")
        cards = soup.select("li.doc")
        if not cards:
            break
        new = 0
        for card in cards:
            a = card.find("a", href=True)
            if not a:
                continue
            doc_id = a["href"].rstrip("/").split("/")[-1]
            title_el = card.select_one(".dt")
            sub_el = card.select_one(".ds")
            badge = card.select_one(".badge")
            row = {
                "id": doc_id,
                "title": title_el.get_text(" ", strip=True) if title_el else "",
                "sub": sub_el.get_text(" ", strip=True) if sub_el else "",
                "badge": badge.get_text(" ", strip=True) if badge else "",
            }
            if doc_id not in seen:
                new += 1
            seen[doc_id] = row
        print(f"page {page}: {len(cards)} cards, new={new}, total={len(seen)}", flush=True)
        with MANIFEST.open("w", encoding="utf-8") as fh:
            for row in seen.values():
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        if new == 0 and page > 1:
            print("no new ids; stopping", flush=True)
            break
        page += 1
        time.sleep(1.0)
    print(f"done: {len(seen)} documents -> {MANIFEST}", flush=True)


if __name__ == "__main__":
    main()
