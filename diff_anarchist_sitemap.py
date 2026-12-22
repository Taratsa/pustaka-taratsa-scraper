"""Diff the live id.anarchistlibraries.net sitemap against everything we already hold.

Known = slugs in earlier sitemap snapshots (2026-12-01 and 2026-12-04 runs)
        + any slug with a row in either upload log or manifest.
Writes output/anarchist_check_20261209/{sitemap_now.txt,new_slugs.json}.
"""

import json
import os
import re
import requests

ROOT = "output"
OUT = os.path.join(ROOT, "anarchist_check_20261209")
os.makedirs(OUT, exist_ok=True)
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
SRC = "https://id.anarchistlibraries.net"


def slugs(text):
    return {m.group(1) for m in re.finditer(r"/library/([^/?#\s]+)", text)}


r = requests.get(SRC + "/sitemap.txt", headers={"User-Agent": UA}, timeout=120)
r.raise_for_status()
open(os.path.join(OUT, "sitemap_now.txt"), "w").write(r.text)
now = slugs(r.text)

known = set()
for p in ("anarchist_id_new/sitemap.txt", "anarchist_latest/sitemap_now.txt",
          "anarchist_latest/sitemap_check_20261204_195456.txt"):
    fp = os.path.join(ROOT, p)
    if os.path.exists(fp):
        known |= slugs(open(fp).read())

held = set()
for p in ("anarchist_id_new/upload_log.jsonl", "anarchist_latest/upload_log.jsonl"):
    fp = os.path.join(ROOT, p)
    if os.path.exists(fp):
        for line in open(fp):
            line = line.strip()
            if line:
                s = json.loads(line).get("slug") or ""
                held.add(re.sub(r"\.epub$", "", s))
for p in ("anarchist_id_new/manifest.json", "anarchist_latest/manifest.json"):
    fp = os.path.join(ROOT, p)
    if os.path.exists(fp):
        d = json.load(open(fp))
        rows = d if isinstance(d, list) else d.get("books", [])
        for b in rows:
            if isinstance(b, dict) and b.get("slug"):
                held.add(b["slug"])

new = sorted(now - known - held)
print("live sitemap slugs:", len(now))
print("known from snapshots:", len(known), " held (log/manifest):", len(held))
print("NEW:", len(new))
json.dump(new, open(os.path.join(OUT, "new_slugs.json"), "w"), indent=1)
for s in new[:60]:
    print("  ", s)
