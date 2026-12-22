#!/usr/bin/env python3
"""Scrape every article from ypkp1965.org into output/ypkp_1965/posts.jsonl.

Site: WordPress. robots.txt disallows only /wp-admin/ (with an allow for
admin-ajax.php); the REST API under /wp-json/ is fair game.

Fields pulled per post: id, date, slug, link, title, content, excerpt,
categories, tags, author, featured_media. Resumable: rows already in the
jsonl are skipped by id.
"""
from __future__ import annotations

import json
import os
import sys
import time

import requests

BASE = "https://ypkp1965.org"
UA = ("PustakaTaratsa-Archiver/1.0 "
      "(https://pustaka.taratsa.id; non-commercial digital library; "
      "respects robots.txt)")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "output", "ypkp_1965")
POSTS = os.path.join(OUT, "posts.jsonl")
FIELDS = ("id,date,slug,link,title,content,excerpt,categories,tags,"
          "author,featured_media")


def session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = UA
    return s


def get(s: requests.Session, path: str, **params) -> requests.Response:
    for attempt in range(5):
        try:
            r = s.get(BASE + path, params=params, timeout=60)
        except requests.RequestException as exc:
            print(f"  net error ({exc}); retry {attempt + 1}", flush=True)
            time.sleep(3 * (attempt + 1))
            continue
        if r.status_code == 200:
            return r
        if r.status_code in (429, 500, 502, 503, 504):
            print(f"  http {r.status_code}; retry {attempt + 1}", flush=True)
            time.sleep(4 * (attempt + 1))
            continue
        raise SystemExit(f"{path} -> http {r.status_code}: {r.text[:200]}")
    raise SystemExit(f"{path}: giving up after retries")


def load_done() -> set[int]:
    done: set[int] = set()
    if os.path.exists(POSTS):
        with open(POSTS, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    done.add(json.loads(line)["id"])
                except Exception:
                    pass
    return done


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    s = session()

    cats = get(s, "/wp-json/wp/v2/categories",
               per_page=100, _fields="id,name,slug,count").json()
    with open(os.path.join(OUT, "categories.json"), "w", encoding="utf-8") as fh:
        json.dump(cats, fh, ensure_ascii=False, indent=1)
    print(f"categories: {len(cats)}", flush=True)

    first = get(s, "/wp-json/wp/v2/posts",
                per_page=1, _fields="id", _enforce_auth_cache_bust=int(time.time()))
    total = int(first.headers.get("X-WP-Total", 0))
    pages = (total + 99) // 100
    print(f"site reports total={total} pages={pages}", flush=True)

    done = load_done()
    print(f"already on disk: {len(done)}", flush=True)

    with open(POSTS, "a", encoding="utf-8") as out:
        for page in range(1, pages + 1):
            r = get(s, "/wp-json/wp/v2/posts", per_page=100, page=page,
                    orderby="date", order="asc", _fields=FIELDS)
            rows = r.json()
            if not rows:
                raise SystemExit(f"page {page}: 200 but zero rows")
            added = 0
            for p in rows:
                if p["id"] in done:
                    continue
                p["fetched_from"] = BASE
                out.write(json.dumps(p, ensure_ascii=False) + "\n")
                done.add(p["id"])
                added += 1
            out.flush()
            print(f"page {page}/{pages}: +{added} (total {len(done)}/{total})",
                  flush=True)
            time.sleep(0.5)

    if len(done) != total:
        print(f"WARNING: {len(done)} rows vs site total {total}", flush=True)
        return 2
    print(f"OK: {len(done)} unique posts", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
