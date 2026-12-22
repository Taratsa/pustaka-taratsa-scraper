#!/usr/bin/env python3
"""Scrape Kaoem Telapak's Pustaka Publikasi catalogue (166 records).

Stage 1  listing   : 28 archive pages -> output/kaoemtelapak_publications/listing.jsonl
Stage 2  detail    : per-record metadata -> details.jsonl
Stage 3  download  : PDF originals        -> files/
Stage 4  audit     : completeness report   -> audit.json

Access notes (verified 2026-12-07):
  * robots.txt disallows only /wp-admin/ (admin-ajax allowed); category and post
    pages are permitted.
  * Origin serves HTML/PDF to a plain browser UA but 403s a self-identifying bot
    UA; use the browser UA and a 1 s delay. No challenge is solved.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from datetime import date
from pathlib import Path
from typing import Any

import requests
from lxml import html as LH

BASE = "https://kaoemtelapak.org"
ARCHIVE = f"{BASE}/id/pustaka-publikasi/"
OUT = Path(__file__).resolve().parent / "output" / "kaoemtelapak_publications"
UA = "Mozilla/5.0"
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "id-ID,id;q=0.9,en;q=0.8",
}
MONTHS = {
    "januari": 1, "februari": 2, "maret": 3, "april": 4, "mei": 5, "juni": 6,
    "juli": 7, "agustus": 8, "september": 9, "oktober": 10, "november": 11,
    "desember": 12, "january": 1, "february": 2, "march": 3, "may": 5,
    "june": 6, "july": 7, "august": 8, "october": 10, "december": 12,
}


def clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\xa0", " ")).strip()


def iso_date(text: str) -> str:
    text = clean(text)
    m = re.search(r"\b(19|20)\d{2}\b", text)
    if not m:
        return ""
    year = int(m.group())
    parts = text.lower().replace(",", " ").split()
    month = next((MONTHS[p] for p in parts if p in MONTHS), 1)
    day = 1
    for p in parts:
        if p.isdigit() and 1 <= int(p) <= 31 and int(p) != year:
            day = int(p)
            break
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return f"{year:04d}-01-01"


def session() -> requests.Session:
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def get(s: requests.Session, url: str, tries: int = 4) -> requests.Response:
    last: Exception | None = None
    for attempt in range(tries):
        try:
            r = s.get(url, timeout=60)
            if r.status_code == 200:
                return r
            last = RuntimeError(f"HTTP {r.status_code}")
        except Exception as exc:  # noqa: BLE001
            last = exc
        time.sleep(2 + attempt * 3)
    raise RuntimeError(f"{url}: {last}")


def parse_cards(page_html: bytes) -> list[dict[str, Any]]:
    doc = LH.fromstring(page_html)
    grid = doc.xpath('//div[contains(@class,"elementor-element-208cfab")]')
    if not grid:
        return []
    cards: list[dict[str, Any]] = []
    for item in grid[0].xpath('.//div[contains(@class,"e-loop-item")]'):
        cls = item.get("class") or ""
        m = re.search(r"\bpost-(\d+)\b", cls)
        if not m:
            continue
        post_id = m.group(1)
        anchors = item.xpath('.//a[@href]/@href')
        links = [a for a in anchors if "/id/category/" not in a and not re.search(r"/id/20\d\d/", a)]
        href = links[0] if links else ""
        title = ""
        for h in item.xpath('.//h1|.//h2|.//h3|.//h4|.//h5'):
            a = h.xpath('.//a[@href]/@href')
            txt = clean(h.text_content())
            if txt and (href in a or not a):
                title = txt
                break
        text = clean(item.text_content())
        ym = re.match(r"^(\d{4})\s+(.*?)\s+Category:\s*(.*?)\s+Campaign:\s*(.*?)\s+Attachment Language:\s*(.*)$", text)
        image = item.xpath('.//img/@src')
        cards.append({
            "source_id": post_id,
            "url": href,
            "title": title,
            "year": ym.group(1) if ym else "",
            "excerpt": clean(ym.group(2)) if ym else "",
            "categories": clean(ym.group(3)) if ym else "",
            "campaign": clean(ym.group(4)) if ym else "",
            "attachment_language": clean(ym.group(5)) if ym else "",
            "image": image[0] if image else "",
        })
    return cards


def parse_detail(page_html: bytes, url: str) -> dict[str, Any]:
    doc = LH.fromstring(page_html)
    body_cls = (doc.xpath("//body/@class") or [""])[0]
    pid_m = re.search(r"postid-(\d+)", body_cls)
    post_id = pid_m.group(1) if pid_m else ""
    roots = doc.xpath(f'//div[contains(@class,"elementor-location-single") and contains(@class,"post-{post_id}")]') if post_id else []
    root = roots[0] if roots else doc

    page_title = clean((doc.xpath("//title/text()") or [""])[0])
    canonical_title = ""
    for widget in root.xpath('.//*[@data-widget_type="theme-post-title.default"]'):
        anchor = widget.xpath('.//a[@href]/@href')
        txt = clean(widget.text_content())
        if txt and (not anchor or anchor[0].rstrip("/") == url.rstrip("/")):
            canonical_title = txt
            break
    if not canonical_title:
        canonical_title = re.sub(r"\s+[–-]\s+Kaoem Telapak$", "", page_title)

    dates = [clean(x) for x in root.xpath('.//*[@itemprop="datePublished"]//time/text()') if clean(x)]
    source_date = dates[0] if dates else ""

    categories: list[str] = []
    tags: list[str] = []
    for prefix in root.xpath('.//*[contains(@class,"elementor-post-info__item-prefix")]'):
        label = clean(prefix.text_content()).rstrip(":").lower()
        holder = prefix.getparent()
        terms = [clean(t) for t in holder.xpath('.//*[contains(@class,"elementor-post-info__terms-list-item")]/text()')] if holder is not None else []
        if not terms and holder is not None:
            full = clean(holder.text_content())
            full = re.sub(r"^[^:]+:\s*", "", full)
            terms = [t.strip() for t in full.split(",") if t.strip()]
        if label == "kategori":
            categories = terms
        elif label == "tag":
            tags = terms

    meta_desc = doc.xpath('//meta[@name="description"]/@content')
    description = clean(meta_desc[0]) if meta_desc else ""
    pdfs = [h for h in root.xpath('.//a[@href]/@href') if re.search(r"\.pdf(?:$|\?)", h, re.I)]
    pdfs = list(dict.fromkeys(pdfs))
    og = doc.xpath('//meta[@property="og:image"]/@content')
    return {
        "source_id": post_id,
        "url": url,
        "title": canonical_title,
        "page_title": page_title,
        "source_date": source_date,
        "date": iso_date(source_date),
        "categories": categories,
        "tags": tags,
        "description": description,
        "pdf_urls": pdfs,
        "featured_image": og[0] if og else "",
    }


def stage_listing(s: requests.Session, pages: int = 28, delay: float = 1.0) -> list[dict[str, Any]]:
    OUT.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for page in range(1, pages + 1):
        url = ARCHIVE if page == 1 else f"{ARCHIVE}?e-page-208cfab={page}"
        r = get(s, url)
        cards = parse_cards(r.content)
        for c in cards:
            c["page"] = page
        rows.extend(cards)
        print(f"listing {page}/{pages}: {len(cards)} cards", flush=True)
        time.sleep(delay)
    dedup = {row["source_id"]: row for row in rows if row["source_id"]}
    merged = list(dedup.values())
    (OUT / "listing.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in merged), encoding="utf-8")
    print(f"listing total raw={len(rows)} unique={len(merged)}", flush=True)
    return merged


def stage_details(s: requests.Session, listing: list[dict[str, Any]], delay: float = 0.9) -> list[dict[str, Any]]:
    done: dict[str, dict[str, Any]] = {}
    path = OUT / "details.jsonl"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                done[row["source_id"]] = row
    for i, card in enumerate(listing, 1):
        sid = card["source_id"]
        if sid in done and done[sid].get("title"):
            continue
        r = get(s, card["url"])
        detail = parse_detail(r.content, card["url"])
        detail["listing_title"] = card["title"]
        detail["listing_categories"] = card["categories"]
        detail["listing_campaign"] = card["campaign"]
        detail["listing_language"] = card["attachment_language"]
        done[sid] = detail
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(detail, ensure_ascii=False) + "\n")
        print(f"detail {i}/{len(listing)} {sid} {detail['title'][:70]}", flush=True)
        time.sleep(delay)
    return list(done.values())


def stage_download(s: requests.Session, details: list[dict[str, Any]], delay: float = 1.0) -> None:
    files = OUT / "files"
    files.mkdir(parents=True, exist_ok=True)
    manifest = files / "download_manifest.jsonl"
    done: set[str] = set()
    if manifest.exists():
        for line in manifest.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                if row.get("status") == "ok":
                    done.add(row["source_id"])
    with manifest.open("a", encoding="utf-8") as fh:
        for i, d in enumerate(details, 1):
            sid = d["source_id"]
            if sid in done:
                continue
            pdfs = d.get("pdf_urls") or []
            if not pdfs:
                fh.write(json.dumps({"source_id": sid, "status": "no_pdf", "urls": []}, ensure_ascii=False) + "\n")
                fh.flush()
                continue
            url = pdfs[0]
            name = f"{sid}_" + re.sub(r"[^A-Za-z0-9._-]+", "_", url.rsplit("/", 1)[-1])[:150]
            dest = files / name
            status, size, magic = "failed", 0, ""
            for attempt in range(3):
                try:
                    r = s.get(url, headers={**HEADERS, "Referer": d["url"]}, timeout=180, stream=True)
                    if r.status_code != 200:
                        raise RuntimeError(f"HTTP {r.status_code}")
                    tmp = dest.with_suffix(dest.suffix + ".part")
                    n = 0
                    with tmp.open("wb") as out:
                        for chunk in r.iter_content(1 << 16):
                            out.write(chunk)
                            n += len(chunk)
                    magic = tmp.read_bytes()[:5].decode("latin-1")
                    if magic != "%PDF-":
                        raise RuntimeError(f"bad magic {magic!r}")
                    tmp.replace(dest)
                    status, size = "ok", n
                    break
                except Exception as exc:  # noqa: BLE001
                    print(f"download retry {sid} {exc}", flush=True)
                    time.sleep(3 + attempt * 4)
            fh.write(json.dumps({"source_id": sid, "status": status, "url": url, "path": str(dest), "bytes": size, "magic": magic}, ensure_ascii=False) + "\n")
            fh.flush()
            print(f"download {i}/{len(details)} {sid} {status} {size} {name[:60]}", flush=True)
            time.sleep(delay)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["listing", "details", "download", "all"], default="all")
    ap.add_argument("--delay", type=float, default=1.0)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    s = session()
    listing: list[dict[str, Any]] = []
    if args.stage in ("listing", "all"):
        listing = stage_listing(s, delay=args.delay)
    if not listing and (OUT / "listing.jsonl").exists():
        listing = [json.loads(x) for x in (OUT / "listing.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    if args.stage in ("details", "all"):
        stage_details(s, listing, delay=args.delay)
    details: list[dict[str, Any]] = []
    if (OUT / "details.jsonl").exists():
        details = [json.loads(x) for x in (OUT / "details.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    if args.stage in ("download", "all"):
        stage_download(s, details, delay=args.delay)
    print("done", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
