#!/usr/bin/env python3
"""Build one EPUB per Subkultur Indonesia (subkulturindonesia.wordpress.com) post.

WordPress.com public API -> posts.jsonl in the WP-REST shape the shared
builder expects, then reuse build_19651966_epubs' image/build/audit stages.

Usage: build_subkultur_epubs.py [fetch|all|images|build|audit]
"""
from __future__ import annotations

import json
import os
import re
import sys

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import build_19651966_epubs as B  # noqa: E402

BASE = "https://subkulturindonesia.wordpress.com"
API = ("https://public-api.wordpress.com/rest/v1.1/sites/"
       "subkulturindonesia.wordpress.com/posts/")
OUT = os.path.join(HERE, "output", "subkulturindonesia")
POSTS = os.path.join(OUT, "posts.jsonl")
CATS = os.path.join(OUT, "categories.json")
MEDIA = os.path.join(OUT, "media.json")

AUTHOR = "Redaksi Subkultur Indonesia"
PUBLISHER = "Subkultur Indonesia"
RIGHTS = ("Hak cipta artikel milik penulis dan media asal sebagaimana "
          "dicantumkan dalam artikel.")
UA = ("PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; "
      "non-commercial digital library)")


def fetch() -> None:
    os.makedirs(OUT, exist_ok=True)
    rows, page = [], 1
    while True:
        r = requests.get(API, params={
            "number": 100, "page": page,
            "fields": "ID,date,slug,title,content,excerpt,URL,featured_image,categories",
        }, headers={"User-Agent": UA}, timeout=90)
        r.raise_for_status()
        data = r.json()
        batch = data.get("posts") or []
        rows.extend(batch)
        print(f"page {page}: {len(batch)} (found {data.get('found')})", flush=True)
        if len(rows) >= int(data.get("found") or 0) or not batch:
            break
        page += 1

    cats = {}
    out_posts, media = [], {}
    for n, p in enumerate(rows, 1):
        cnames = [c.get("name") for c in (p.get("categories") or {}).values()]
        cids = []
        for name in cnames:
            cid = cats.setdefault(name, len(cats) + 1)
            cids.append(cid)
        mid = 0
        if p.get("featured_image"):
            mid = 900000 + n
            media[str(mid)] = {"url": p["featured_image"]}
        out_posts.append({
            "id": p["ID"],
            "date": p["date"],
            "slug": p["slug"],
            "link": p["URL"],
            "title": {"rendered": p.get("title") or ""},
            "content": {"rendered": p.get("content") or ""},
            "excerpt": {"rendered": p.get("excerpt") or ""},
            "featured_media": mid,
            "categories": cids,
        })

    with open(POSTS, "w", encoding="utf-8") as fh:
        for p in out_posts:
            fh.write(json.dumps(p, ensure_ascii=False) + "\n")
    json.dump([{"id": i, "name": n} for n, i in cats.items()],
              open(CATS, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(media, open(MEDIA, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"posts {len(out_posts)}; categories {len(cats)}; featured {len(media)}")


def patch() -> None:
    B.OUT = OUT
    B.POSTS = POSTS
    B.MEDIA = MEDIA
    B.IMGMAP = os.path.join(OUT, "images.json")
    B.CACHE = os.path.join(OUT, "image_cache")
    B.EPUBS = os.path.join(OUT, "epubs")
    B.MANIFEST = os.path.join(OUT, "books_manifest.json")
    B.SKIP = os.path.join(OUT, "skipped.json")
    B.BASE = BASE
    B.AUTHOR = AUTHOR
    B.PUBLISHER = PUBLISHER
    B.RIGHTS = RIGHTS
    B.LANG = "ind"


def main() -> int:
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    patch()
    if stage in ("fetch", "all"):
        fetch()
    if stage in ("images", "all"):
        B.stage_images()
    if stage in ("build", "all"):
        B.stage_build()
    if stage in ("audit", "all"):
        return B.audit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
