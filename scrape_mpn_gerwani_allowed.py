#!/usr/bin/env python3
"""Fetch the MPN SIDAK OCR pages permitted by robots.txt.

The Langka source links use /arsip/detail/<id>/sheet?q=..., which MPN
robots.txt disallows.  MPN's equivalent /arsip/page/<id>/sheet route is
allowed and exposes the catalogue card plus OCR transcription.  This script
never fetches /arsip/storage/resize/ image URLs; they are recorded only as
held scan links.
"""
from __future__ import annotations

import fcntl
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "langka_gerwani"
MANIFEST = OUT / "source_manifest.jsonl"
RESULT = OUT / "mpn_allowed_ocr.jsonl"
LOG = OUT / "mpn_ocr_run.log"
LOCK = OUT / "mpn_ocr.lock"
UA = (
    "PustakaTaratsa-Archiver/1.0 "
    "(https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
)
BASE = "https://mpn.komdigi.go.id"


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def log(message: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def card_value(text: str, label: str, next_label: str) -> str:
    match = re.search(
        rf"{re.escape(label)}:\s*(.*?)\s*{re.escape(next_label)}:",
        text,
        flags=re.I | re.S,
    )
    return clean(match.group(1)) if match else ""


def parse_page(html: str, page_url: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    title = clean(soup.title.get_text(" ", strip=True) if soup.title else "")

    meta_card = None
    for card in soup.select(".card-body"):
        text = clean(card.get_text(" ", strip=True))
        if "Nama:" in text and "Tipe:" in text and "Tanggal:" in text:
            meta_card = text
            break
    meta_card = meta_card or ""
    name = card_value(meta_card, "Nama", "Tipe")
    item_type = card_value(meta_card, "Tipe", "Tanggal")
    date = card_value(meta_card, "Tanggal", "Halaman")
    page_number = ""
    page_match = re.search(r"Halaman:\s*([0-9A-Za-z-]+)", meta_card, re.I)
    if page_match:
        page_number = clean(page_match.group(1))

    content = ""
    content_heading = next(
        (h for h in soup.find_all(["h1", "h2", "h3", "h4", "h5"]) if clean(h.get_text(" ", strip=True)).lower() == "konten"),
        None,
    )
    if content_heading:
        parent = content_heading.find_parent(class_="card-body") or content_heading.parent
        content = clean(parent.get_text(" ", strip=True))
        content = re.sub(r"^Konten\s*", "", content, flags=re.I)

    image_urls = []
    for image in soup.find_all("img", src=True):
        src = urljoin(page_url, image["src"])
        if "/arsip/storage/" in src:
            image_urls.append(src)
    image_urls = sorted(set(image_urls))

    page_links = []
    for link in soup.find_all("a", href=True):
        href = urljoin(page_url, link["href"])
        if re.search(r"/arsip/page/\d+/sheet(?:$|[?])", href):
            page_links.append(href)
    page_links = sorted(set(page_links))

    licence = ""
    licence_link = soup.find("a", attrs={"rel": lambda value: value and "license" in str(value).lower()})
    if licence_link and licence_link.get("href"):
        licence = licence_link["href"]

    return {
        "page_url": page_url,
        "page_title": title,
        "name": name,
        "type": item_type,
        "date": date,
        "page": page_number,
        "ocr": content,
        "ocr_words": len(content.split()),
        "image_urls_held": image_urls,
        "page_links": page_links,
        "license": licence,
    }


def load_queue() -> list[dict]:
    rows = []
    seen = set()
    with MANIFEST.open(encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            source = row.get("source_url") or ""
            match = re.search(r"https?://mpn\.komdigi\.go\.id/arsip/detail/(\d+)/sheet", source)
            if not match or match.group(1) in seen:
                continue
            seen.add(match.group(1))
            rows.append(
                {
                    "record_id": row.get("id"),
                    "mpn_id": match.group(1),
                    "langka_source_url": source,
                    "langka_title": (row.get("ld") or {}).get("name") or "",
                    "langka_date": (row.get("ld") or {}).get("datePublished") or "",
                    "page_url": f"{BASE}/arsip/page/{match.group(1)}/sheet",
                }
            )
    return rows


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    lock_fh = LOCK.open("w", encoding="utf-8")
    try:
        fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("another MPN OCR runner is active; exiting")
        return

    done = {}
    if RESULT.exists():
        with RESULT.open(encoding="utf-8") as fh:
            for line in fh:
                row = json.loads(line)
                done[row["mpn_id"]] = row

    queue = load_queue()
    log(f"queue={len(queue)} done={len(done)}")
    session = requests.Session()
    session.headers.update({"User-Agent": UA})
    with RESULT.open("a", encoding="utf-8") as out:
        for number, item in enumerate(queue, 1):
            if item["mpn_id"] in done:
                continue
            row = dict(item)
            try:
                response = session.get(item["page_url"], timeout=(30, 90))
                row["http_status"] = response.status_code
                row["bytes"] = len(response.content)
                if response.status_code != 200:
                    row["status"] = "http_error"
                    row["error"] = f"HTTP {response.status_code}"
                elif b"Sistem Informasi Database Koleksi" not in response.content:
                    row["status"] = "unexpected_body"
                    row["error"] = "MPN SIDAK marker absent"
                else:
                    row.update(parse_page(response.text, item["page_url"]))
                    row["status"] = "ok"
                    row["scan_policy"] = "held: /arsip/storage/resize/ disallowed by robots.txt"
                    log(
                        f"{number}/{len(queue)} ok {item['mpn_id']} "
                        f"words={row['ocr_words']} images={len(row['image_urls_held'])} {row['name']}"
                    )
            except Exception as exc:  # keep the queue resumable
                row["status"] = "error"
                row["error"] = f"{type(exc).__name__}: {exc}"
                log(f"{number}/{len(queue)} ERROR {item['mpn_id']} {row['error']}")
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            done[item["mpn_id"]] = row
            time.sleep(1.0)

    counts = {}
    for row in done.values():
        counts[row.get("status", "unknown")] = counts.get(row.get("status", "unknown"), 0) + 1
    log(f"done {counts}")


if __name__ == "__main__":
    main()
