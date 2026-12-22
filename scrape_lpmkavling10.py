#!/usr/bin/env python3
"""Inventory the robots-allowed LPM Kavling 10 download category."""
from __future__ import annotations
import hashlib, json, re, time
from pathlib import Path
from urllib.parse import urljoin
import requests
from lxml import html

ROOT = Path(__file__).resolve().parent / "output" / "lpmkavling10"
ROOT.mkdir(parents=True, exist_ok=True)
BASE = "https://lpmkavling10.com"
CATEGORY = BASE + "/category/unduh-produk/"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
HEADERS = {"User-Agent": UA}


def clean(s: str) -> str:
    return " ".join((s or "").split())


def listing_rows(doc, page: int):
    rows = []
    for article in doc.xpath("//article"):
        links = article.xpath('.//a[@href]')
        hrefs = [urljoin(BASE, a.get("href")) for a in links]
        # The first post permalink is the canonical article URL; ignore category/tag/comment links.
        post_url = next((u for u in hrefs if re.match(rf"{re.escape(BASE)}/\d{{4}}/\d{{2}}/[^/]+/?$", u)), None)
        if not post_url:
            continue
        title = clean(" ".join(article.xpath('.//*[contains(@class,"entry-title") or contains(@class,"post-title") or self::h2 or self::h3]//text()')))
        if not title:
            title = clean(article.text_content())[:220]
        date = clean(" ".join(article.xpath('.//time/@datetime | .//time//text()')))
        rows.append({"page": page, "url": post_url, "title": title, "date": date, "raw_links": sorted(set(hrefs))})
    return rows


s = requests.Session(); s.headers.update(HEADERS)
all_rows = []
page_meta = []
for page in range(1, 15):
    url = CATEGORY if page == 1 else f"{CATEGORY}page/{page}/"
    r = s.get(url, timeout=60); r.raise_for_status(); r.encoding = "utf-8"
    (ROOT / f"category-{page}.html").write_text(r.text, encoding="utf-8")
    doc = html.fromstring(r.text)
    rows = listing_rows(doc, page)
    page_meta.append({"page": page, "url": url, "http": r.status_code, "bytes": len(r.content), "rows": len(rows), "title": clean(doc.xpath("string(//title)"))})
    all_rows.extend(rows)
    print(f"page {page}/14: {len(rows)} posts", flush=True)
    time.sleep(1.0)

# Dedupe by permalink, retaining all listing pages as provenance.
by_url = {}
for row in all_rows:
    by_url.setdefault(row["url"], {**row, "listing_pages": []})["listing_pages"].append(row["page"])
for row in by_url.values():
    row["listing_pages"] = sorted(set(row["listing_pages"]))

(ROOT / "category_manifest.json").write_text(json.dumps({"pages": page_meta, "posts": list(by_url.values())}, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"pages={len(page_meta)} listed_rows={len(all_rows)} unique_posts={len(by_url)}", flush=True)
