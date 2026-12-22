#!/usr/bin/env python3
"""Inventory LPM Kavling 10's actual Unduh Produk posts via WordPress REST.

The public category HTML repeats sidebar posts and is not a trustworthy count.
Category 85's REST response is authoritative (X-WP-Total). This script saves
raw API pages and a normalized manifest without downloading files.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from lxml import html

ROOT = Path(__file__).resolve().parent / "output" / "lpmkavling10"
ROOT.mkdir(parents=True, exist_ok=True)
BASE = "https://lpmkavling10.com"
API = f"{BASE}/wp-json/wp/v2/posts"
CATEGORY_ID = 85
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
HEADERS = {"User-Agent": UA, "Accept": "application/json"}


def clean(value: str) -> str:
    return " ".join((value or "").split())


def text(node) -> str:
    return clean(node.text_content()) if node is not None else ""


def extract_urls(content: str, post_url: str) -> list[dict[str, str]]:
    root = html.fragment_fromstring(content or "", create_parent="div")
    found: list[dict[str, str]] = []
    for node in root.xpath('.//a[@href] | .//iframe[@src] | .//embed[@src] | .//object[@data]'):
        attr = "href" if node.tag == "a" else ("src" if node.tag in {"iframe", "embed"} else "data")
        raw = str(node.get(attr) or "").strip()
        if not raw:
            continue
        url = urljoin(post_url, raw)
        found.append({"url": url, "text": text(node), "tag": node.tag})
    unique: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in found:
        if item["url"] not in seen:
            unique.append(item); seen.add(item["url"])
    return unique


def classify(url: str) -> str:
    low = url.lower()
    host = urlparse(url).netloc.lower()
    if "anyflip.com" in host:
        return "anyflip"
    if "dropbox.com" in host:
        return "dropbox"
    if "drive.google.com" in host or "docs.google.com" in host:
        return "google_drive"
    if re.search(r"\.pdf(?:[?#]|$)", low):
        return "direct_pdf"
    return "other"


def categories(post: dict) -> list[str]:
    groups = (post.get("_embedded") or {}).get("wp:term") or []
    out = []
    for group in groups:
        for item in group or []:
            value = clean(str(item.get("name") or ""))
            if value and value not in out:
                out.append(value)
    return out


def main() -> int:
    session = requests.Session(); session.headers.update(HEADERS)
    page = 1; all_posts: list[dict] = []; total = None; pages = None
    while True:
        params = {"categories": CATEGORY_ID, "per_page": 100, "page": page, "_embed": "author,wp:term"}
        response = session.get(API, params=params, timeout=90)
        response.raise_for_status()
        if total is None:
            total = int(response.headers.get("X-WP-Total", "0"))
            pages = int(response.headers.get("X-WP-TotalPages", "0"))
        raw_path = ROOT / f"wp-posts-category-{page}.json"
        raw_path.write_bytes(response.content)
        posts = response.json()
        all_posts.extend(posts)
        print(f"page={page}/{pages} rows={len(posts)} total={total}", flush=True)
        if page >= (pages or 1) or not posts:
            break
        page += 1
        time.sleep(1.0)

    rows = []
    for post in all_posts:
        post_url = str(post.get("link") or "")
        urls = extract_urls((post.get("content") or {}).get("rendered", ""), post_url)
        rows.append({
            "id": post.get("id"),
            "url": post_url,
            "slug": post.get("slug", ""),
            "title": clean((post.get("title") or {}).get("rendered", "")),
            "published": post.get("date", ""),
            "modified": post.get("modified", ""),
            "author": ((post.get("_embedded") or {}).get("author") or [{}])[0].get("name", ""),
            "categories": categories(post),
            "excerpt": clean(text(html.fragment_fromstring((post.get("excerpt") or {}).get("rendered", "") or "<p></p>", create_parent="div"))),
            "source_urls": [{**u, "kind": classify(u["url"])} for u in urls],
            "content_sha256": hashlib.sha256((post.get("content") or {}).get("rendered", "").encode()).hexdigest(),
        })
    rows.sort(key=lambda r: (r["published"], r["id"]), reverse=True)
    manifest = {"source": BASE, "category_id": CATEGORY_ID, "category_url": f"{BASE}/category/unduh-produk/", "api": API, "total": total, "pages": pages, "posts": rows}
    (ROOT / "source_manifest_v2.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    counts = {}
    for row in rows:
        for item in row["source_urls"]:
            counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    print(json.dumps({"api_total": total, "saved_posts": len(rows), "url_kinds": counts, "posts_with_sources": sum(bool(r["source_urls"]) for r in rows)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
