#!/usr/bin/env python3
"""Scrape ICW Laporan Akhir Tahun records and their source PDFs."""
from __future__ import annotations

import html
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "antikorupsi_laporan_akhir_tahun"
DETAIL = OUT / "details.jsonl"
FILES = OUT / "files"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
CATEGORY = "https://antikorupsi.org/id/category/laporan-akhir-tahun"


def fetch(url: str, *, timeout: int = 90) -> bytes:
    req = Request(url, headers={"User-Agent": UA})
    with urlopen(req, timeout=timeout) as r:
        data = r.read()
        if getattr(r, "status", 200) != 200:
            raise RuntimeError(f"HTTP {getattr(r, 'status', '?')} for {url}")
        return data


def clean(fragment: str) -> str:
    fragment = re.sub(r"<script\b.*?</script>|<style\b.*?</style>", " ", fragment, flags=re.I | re.S)
    fragment = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.I)
    fragment = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", html.unescape(fragment)).strip()


def first(pattern: str, text: str, flags: int = re.S | re.I) -> str:
    m = re.search(pattern, text, flags)
    return clean(m.group(1)) if m else ""


def attrs(tag: str, name: str) -> str:
    m = re.search(rf"\b{name}\s*=\s*([\"'])(.*?)\1", tag, re.I | re.S)
    return html.unescape(m.group(2)).strip() if m else ""


def article_links(category_html: str) -> list[dict]:
    rows = []
    seen = set()
    # The current Drupal theme uses .newstitle cards.
    for m in re.finditer(r'<div\s+class=["\']newstitle["\'][^>]*>\s*<a\s+([^>]+)>(.*?)</a>', category_html, re.I | re.S):
        href = attrs(m.group(1), "href")
        url = urljoin("https://antikorupsi.org", href)
        title = clean(m.group(2))
        if "/id/" not in url or url in seen:
            continue
        seen.add(url)
        rows.append({"source_url": url, "listing_title": title})
    return rows


def parse_detail(source_url: str, listing_title: str, body: str) -> dict:
    canonical = first(r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)', body)
    title = first(r'<div[^>]+class=["\'][^"\']*field--name-node-title[^"\']*["\'][^>]*>.*?<h2[^>]*>(.*?)</h2>', body)
    if not title:
        title = listing_title
    subtitle = first(r'<div[^>]+class=["\'][^"\']*field--name-field-subtitle[^"\']*["\'][^>]*>(.*?)</div>', body)
    posted = first(r'<div[^>]+class=["\'][^"\']*field--name-node-post-date[^"\']*["\'][^>]*>(.*?)</div>', body)
    image = first(r'<div[^>]+class=["\'][^"\']*field--name-field-image[^"\']*["\'][^>]*>.*?<img[^>]+src=["\']([^"\']+)', body)
    image = urljoin(source_url, image) if image else ""
    body_html = first(r'<div[^>]+class=["\'][^"\']*field--name-body[^"\']*["\'][^>]*>(.*?)</div>\s*\n\s*<div[^>]+class=["\'][^"\']*field--name-field-dokumen', body)
    description = clean(body_html)
    file_url = ""
    file_name = ""
    file_type = ""
    file_length = ""
    fm = re.search(r'<div[^>]+class=["\'][^"\']*field--name-field-dokumen[^"\']*["\'][^>]*>(.*?)</div>\s*(?:<div|</div>)', body, re.I | re.S)
    if fm:
        am = re.search(r'<a\s+([^>]+)>(.*?)</a>', fm.group(1), re.I | re.S)
        if am:
            file_url = urljoin(source_url, attrs(am.group(1), "href"))
            file_name = clean(am.group(2))
            file_type = attrs(am.group(1), "type")
            lm = re.search(r"length\s*[:=]\s*([0-9]+)", am.group(1), re.I)
            file_length = lm.group(1) if lm else ""
    if not file_url:
        # Fallback: find any PDF href in the document.
        for m in re.finditer(r'<a\s+([^>]+href=["\'][^"\']+\.pdf[^"\']*["\'][^>]*)>', body, re.I | re.S):
            file_url = urljoin(source_url, attrs(m.group(1), "href"))
            file_name = Path(file_url.split("?", 1)[0]).name
            file_type = attrs(m.group(1), "type")
            break
    tags_block = first(r'<div[^>]+class=["\'][^"\']*field--name-field-tags1[^"\']*["\'][^>]*>(.*?)</div>\s*</div>', body)
    tags = [clean(x) for x in re.findall(r'<a[^>]*>(.*?)</a>', tags_block, re.I | re.S)]
    year = ""
    ym = re.search(r"\b(20[0-2][0-9])\b", title)
    if ym:
        year = ym.group(1)
    return {
        "source_url": source_url,
        "canonical_url": canonical,
        "title": title,
        "subtitle": subtitle,
        "posted_at": posted,
        "report_year": year,
        "description": description,
        "tags": tags,
        "image_url": image,
        "file_url": file_url,
        "file_name": file_name,
        "file_type": file_type,
        "file_length_advertised": file_length,
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    FILES.mkdir(parents=True, exist_ok=True)
    category = fetch(CATEGORY).decode("utf-8", "replace")
    links = article_links(category)
    if len(links) != 16:
        raise SystemExit(f"expected 16 category entries, found {len(links)}")
    rows = []
    for i, item in enumerate(links, 1):
        raw = fetch(item["source_url"]).decode("utf-8", "replace")
        row = parse_detail(item["source_url"], item["listing_title"], raw)
        row["detail_http"] = 200
        if not row["file_url"]:
            row["file_status"] = "no_file_link"
        else:
            # Preserve the source filename, but sanitize path separators.
            fn = re.sub(r"[^A-Za-z0-9._-]+", "_", row["file_name"] or Path(row["file_url"].split("?", 1)[0]).name)
            dest = FILES / f"{row['report_year'] or i:04}_{fn}"
            part = dest.with_suffix(dest.suffix + ".part")
            if not dest.exists():
                data = fetch(row["file_url"], timeout=300)
                if not data.startswith(b"%PDF"):
                    raise RuntimeError(f"not a PDF: {row['file_url']} ({data[:20]!r})")
                part.write_bytes(data)
                part.replace(dest)
                time.sleep(1.5)
            size = dest.stat().st_size
            row["local_file"] = str(dest.relative_to(ROOT))
            row["file_size"] = size
            row["file_status"] = "ok"
        rows.append(row)
        print(f"{i}/{len(links)} {row['report_year']} {row['title'][:70]} file={row['file_status']}", flush=True)
    DETAIL.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    json.dump({"category": CATEGORY, "count": len(rows), "rows": rows}, open(OUT / "manifest.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"count": len(rows), "files": sum(r.get("file_status") == "ok" for r in rows), "no_file": sum(r.get("file_status") != "ok" for r in rows)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
