#!/usr/bin/env python3
"""Enumerate the Taratsa OPDS 'new' feed into a local catalogue index.

/opds/new?offset=N returns 30 entries per page; a large offset returns zero
entries with HTTP 200, so we stop after two consecutive empty pages.

Output: output/taratsa_opds_index.jsonl  {id,title,author,publisher,updated,formats}
and    output/taratsa_opds_index.json   {built_at, count, pages}
Resumable: re-running rewrites the file from scratch (it is cheap, ~730 pages).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import re as _re

from lxml import etree as ET

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output")
BASE = "https://old-pustaka.taratsa.id"
UA = "Hermes-Upload/1.0"
NS = {
    "a": "http://www.w3.org/2005/Atom",
    "dc": "http://purl.org/dc/terms/",
}


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    s = requests.Session()
    s.headers["User-Agent"] = UA
    rows = []
    seen = set()
    empties = 0
    offset = 0
    t0 = time.time()
    while empties < 2 and offset < 200_000:
        for attempt in range(4):
            try:
                r = s.get(f"{BASE}/opds/new", params={"offset": offset}, timeout=45)
                if r.status_code == 200:
                    break
            except requests.RequestException:
                pass
            time.sleep(2 * (attempt + 1))
        else:
            print(f"offset {offset}: giving up")
            break
        raw = _re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", r.content)
        try:
            root = ET.fromstring(raw, ET.XMLParser(recover=True))
        except Exception as exc:  # noqa: BLE001
            print(f"offset {offset}: parse error {exc}; skipping")
            offset += 30
            continue
        entries = root.findall("a:entry", NS)
        if not entries:
            empties += 1
        else:
            empties = 0
            for e in entries:
                link = ""
                bid = None
                fmts = []
                for l in e.findall("a:link", NS):
                    href = l.get("href") or ""
                    m = re.search(r"/opds/download/(\d+)/([a-z0-9]+)", href)
                    if m:
                        bid = int(m.group(1))
                        fmts.append(m.group(2))
                if bid is None:
                    continue
                if bid in seen:
                    continue
                seen.add(bid)
                title = (e.findtext("a:title", default="", namespaces=NS) or "").strip()
                author = (e.findtext("a:author/a:name", default="", namespaces=NS) or "").strip()
                pub = (e.findtext("dc:publisher", default="", namespaces=NS) or "").strip()
                upd = (e.findtext("a:updated", default="", namespaces=NS) or "").strip()
                rows.append({"id": bid, "title": title, "author": author,
                             "publisher": pub, "updated": upd,
                             "formats": sorted(set(fmts))})
        offset += 30
        if offset % 900 == 0:
            el = time.time() - t0
            print(f"offset {offset}: {len(rows)} books ({el:.0f}s)", flush=True)
            with open(os.path.join(OUT, "taratsa_opds_index.jsonl"), "w",
                      encoding="utf-8") as fh:
                for row in rows:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    with open(os.path.join(OUT, "taratsa_opds_index.jsonl"), "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    json.dump({"built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
               "count": len(rows), "last_offset": offset},
              open(os.path.join(OUT, "taratsa_opds_index.json"), "w"), indent=1)
    print(f"done: {len(rows)} books, max id {max(r['id'] for r in rows)}, "
          f"{time.time()-t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
