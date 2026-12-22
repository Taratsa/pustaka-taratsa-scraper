#!/usr/bin/env python3
"""Discover all Indonesian Wikisource periodical scans from /wiki/ pages only.

The MediaWiki API is disallowed by id.wikisource.org robots.txt for generic
agents. This script therefore uses the permitted rendered /wiki/ and Commons
/wiki/File pages, saves raw provenance, and resumes from JSONL.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any

import requests
from lxml import html as lh

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "wikisource_indeks_terbitan_berkala"
TITLES = ROOT / "output" / "wikisource_indeks_terbitan_berkala_titles.json"
INVENTORY = OUT / "inventory.jsonl"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
WIKI = "https://id.wikisource.org"
COMMONS = "https://commons.wikimedia.org"


def fetch(session: requests.Session, url: str, delay: float, timeout: int = 60):
    """GET with polite pacing and Retry-After handling."""
    time.sleep(delay)
    for attempt in range(5):
        try:
            r = session.get(url, timeout=timeout, allow_redirects=True)
        except requests.RequestException as exc:
            if attempt == 4:
                raise RuntimeError(f"GET failed {url}: {exc}") from exc
            time.sleep(2 ** attempt)
            continue
        if r.status_code in (429, 503):
            wait = int(r.headers.get("Retry-After", min(60, 5 * (attempt + 1))))
            time.sleep(wait)
            continue
        return r
    return r


def table_fields(root) -> dict[str, str]:
    fields: dict[str, str] = {}
    content_nodes = root.xpath('//*[@id="mw-content-text"]')
    content = content_nodes[0] if content_nodes else None
    if content is None:
        return fields
    for tr in content.xpath(".//table[1]//tr"):
        cells = [" ".join(c.text_content().split()) for c in tr.xpath("./th|./td")]
        if len(cells) >= 2:
            fields[cells[0].strip().lower()] = cells[1].strip()
    return fields


def commons_file_from_index(root) -> str:
    content_nodes = root.xpath('//*[@id="mw-content-text"]')
    content = content_nodes[0] if content_nodes else None
    if content is None:
        return ""
    for a in content.xpath('.//a[@href]'):
        href = a.get("href") or ""
        if "/wiki/Berkas:" in href:
            part = href.split("/wiki/Berkas:", 1)[1]
            part = urllib.parse.unquote(part.split("?", 1)[0])
            if part.lower().endswith((".pdf", ".djvu")):
                return part
    return ""


def parse_index(session: requests.Session, title: str, delay: float) -> dict[str, Any]:
    url = WIKI + "/wiki/" + urllib.parse.quote(title, safe=":_().,-")
    r = fetch(session, url, delay)
    row: dict[str, Any] = {
        "index_title": title,
        "index_url": url,
        "index_http": r.status_code,
        "index_final_url": r.url,
    }
    if r.status_code != 200:
        row["error"] = f"index HTTP {r.status_code}"
        return row
    r.encoding = "utf-8"
    root = lh.fromstring(r.content)
    f = table_fields(root)
    row.update({
        "title": f.get("judul", title.removeprefix("Indeks:").rsplit(".", 1)[0]),
        "author": f.get("pengarang", ""),
        "publisher": f.get("penerbit", ""),
        "publisher_place": f.get("alamat penerbit", ""),
        "year": f.get("tahun", ""),
        "source_type": f.get("sumber", ""),
        "status": f.get("kemajuan", f.get("progres", "")),
        "series": f.get("seri", ""),
        "wikisource_file": commons_file_from_index(root),
    })
    if not row["wikisource_file"]:
        row["error"] = "no Commons file link on index page"
        return row
    row["commons_url"] = COMMONS + "/wiki/File:" + urllib.parse.quote(row["wikisource_file"], safe=":_().,-")
    return row


def first_text(root, ids: list[str]) -> str:
    for ident in ids:
        nodes = root.xpath(f'//*[@id="{ident}"]')
        if nodes:
            value = " ".join(nodes[0].text_content().split())
            if value:
                return value
    return ""


def parse_commons(session: requests.Session, row: dict[str, Any], delay: float) -> dict[str, Any]:
    url = row.get("commons_url")
    if not url:
        return row
    r = fetch(session, url, delay)
    row["commons_http"] = r.status_code
    row["commons_final_url"] = r.url
    if r.status_code != 200:
        row["error"] = f"Commons HTTP {r.status_code}"
        return row
    r.encoding = "utf-8"
    root = lh.fromstring(r.content)
    # The rendered file page carries the binary's original URL. Prefer the
    # explicit Original file link, otherwise use an upload.wikimedia.org link
    # whose path ends in the source extension.
    candidates = []
    for a in root.xpath('//a[@href]'):
        href = html.unescape(a.get("href") or "")
        if href.startswith("https://upload.wikimedia.org/") and href.lower().split("?", 1)[0].endswith((".pdf", ".djvu")):
            candidates.append(href.split("?", 1)[0])
    row["original_url"] = candidates[0] if candidates else ""
    def field_value(ident: str) -> str:
        nodes = root.xpath(f'//*[@id="{ident}"]/following-sibling::td[1]')
        return " ".join(nodes[0].text_content().split()) if nodes else ""
    row["commons_author"] = field_value("fileinfotpl_aut") or field_value("fileinfotpl_creator")
    row["commons_date"] = field_value("fileinfotpl_date")
    row["commons_source"] = field_value("fileinfotpl_src") or field_value("fileinfotpl_source")
    row["commons_description"] = field_value("fileinfotpl_desc")
    row["license"] = first_text(root, ["licensetpl_short", "licensetpl_long", "license-text"])
    if not row["license"]:
        body = " ".join(root.text_content().split())
        for marker in ("Public domain", "CC BY-SA 4.0", "CC BY-SA 3.0", "CC BY 4.0", "CC0"):
            if marker.lower() in body.lower():
                row["license"] = marker
                break
    lic = (row.get("license") or "").lower()
    row["rights_class"] = (
        "public-domain" if "public domain" in lic or "domain publik" in lic
        else "cc-permissive" if "cc by" in lic or "cc0" in lic or "creative commons" in lic
        else "unknown"
    )
    row["file_found"] = bool(row.get("original_url"))
    return row


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    titles = json.loads(TITLES.read_text(encoding="utf-8"))
    done: dict[str, dict[str, Any]] = {}
    if INVENTORY.exists():
        for line in INVENTORY.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                done[r.get("index_title", "")] = r
            except json.JSONDecodeError:
                pass
    queue = [t for t in titles if t not in done]
    if args.limit:
        queue = queue[:args.limit]
    print(f"titles={len(titles)} done={len(done)} queue={len(queue)}", flush=True)
    session = requests.Session()
    session.headers["User-Agent"] = UA
    # Start with the permitted rendered page; never call /w/api.php here.
    with INVENTORY.open("a", encoding="utf-8") as fh:
        for i, title in enumerate(queue, 1):
            try:
                row = parse_index(session, title, args.delay)
                if row.get("commons_url"):
                    row = parse_commons(session, row, args.delay)
            except Exception as exc:  # noqa: BLE001
                row = {"index_title": title, "error": repr(exc)}
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
            done[title] = row
            print(f"{i}/{len(queue)} {title[:56]} | file={bool(row.get('original_url'))} | licence={row.get('license','')[:30]} | err={row.get('error','')}", flush=True)
    # Summary is a durable checkpoint, not a claim that every file is ready.
    rows = list(done.values())
    summary = {
        "titles": len(titles),
        "inventory_rows": len(rows),
        "index_ok": sum(r.get("index_http") == 200 for r in rows),
        "file_found": sum(bool(r.get("original_url")) for r in rows),
        "public_domain": sum(r.get("rights_class") == "public-domain" for r in rows),
        "cc_permissive": sum(r.get("rights_class") == "cc-permissive" for r in rows),
        "rights_unknown": sum(r.get("rights_class") == "unknown" for r in rows),
        "errors": sum(bool(r.get("error")) for r in rows),
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    (OUT / "inventory_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
