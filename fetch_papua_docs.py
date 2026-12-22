#!/usr/bin/env python3
"""Fetch metadata and hosted PDFs for papua.logosid.app readable documents.

Per document: the detail page supplies `p.sub` (creator · date · category ·
language · pages) and `p.srcsum` (the archive's own summary); the file comes
from pdfpapua.logosid.app/doc/<ID>.pdf. Resumable: rows already marked
`downloaded` with a valid file are skipped.

Deliberate omission: the archive's PAP-S-* identifier is NOT written into any
PDF metadata (operator instruction). Provenance stays in this local manifest.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

OUT = Path("output/papua_logosid")
FILES = OUT / "files"
FILES.mkdir(parents=True, exist_ok=True)
DOCS = OUT / "docs.jsonl"
LEDGER = OUT / "downloads.jsonl"
BASE = "https://papua.logosid.app"
PDF_BASE = "https://pdfpapua.logosid.app/doc"
UA = "PustakaTaratsa-Archiver/1.0 (+https://pustaka.taratsa.id; non-commercial digital library)"

MONTHS = {
    "januari": 1, "februari": 2, "maret": 3, "april": 4, "mei": 5, "juni": 6,
    "juli": 7, "agustus": 8, "september": 9, "oktober": 10, "november": 11, "desember": 12,
}
LANGS = {"inggris": "eng", "indonesia": "ind", "belanda": "dut", "jerman": "ger", "prancis": "fre"}


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)


def iso_date(text: str) -> str:
    text = text.strip()
    m = re.match(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", text)
    if m:
        month = MONTHS.get(m.group(2).lower())
        if month:
            return f"{int(m.group(3)):04d}-{month:02d}-{int(m.group(1)):02d}"
    m = re.match(r"(\d{4})", text)
    return f"{m.group(1)}-01-01" if m else ""


def looks_personal(name: str) -> bool:
    """True for 'Wing, J., & King, P.' style citations, False for bodies."""
    if not name:
        return False
    if re.search(r"\b(Inc|Ltd|Press|University|Institute|Centre|Center|Commission|"
                 r"Council|Foundation|Organisation|Organization|Monitor|Watch|"
                 r"Committee|Assembly|Union|Bank|School|College|Department|Ministry|"
                 r"Agency|Programme|Program|Network|Project|Group|Society|Association|"
                 r"Archive|Archives|Library|Research|Studies|TAPOL|IDMC|ICJ|AHRC|"
                 r"UN|PBB|Yale|Harvard|Oxford|Leiden|Cornell|Sydney|Wollongong)\b", name, re.I):
        return False
    return bool(re.search(r"[A-Z][a-z]+,\s*[A-Z]\.", name) or "&" in name or re.search(r"\band\b", name))


def parse_sub(sub: str) -> dict:
    parts = [p.strip() for p in sub.split("·")]
    creator = parts[0] if parts else ""
    date_raw = parts[1] if len(parts) > 1 else ""
    category = parts[2] if len(parts) > 2 else ""
    language = ""
    pages = None
    for part in parts:
        low = part.lower()
        if low.startswith("bahasa"):
            language = LANGS.get(low.replace("bahasa", "").strip(), "")
        m = re.match(r"(\d+)\s*halaman", low)
        if m:
            pages = int(m.group(1))
    personal = looks_personal(creator)
    return {
        "creator_raw": creator,
        "author": creator if personal else "",
        "publisher": "" if personal else creator,
        "date_raw": date_raw,
        "date": iso_date(date_raw),
        "category": category,
        "language": language,
        "pages": pages,
    }


def main() -> None:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    pause = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
    docs = [json.loads(line) for line in DOCS.open(encoding="utf-8")]
    done: dict[str, dict] = {}
    if LEDGER.exists():
        for line in LEDGER.open(encoding="utf-8"):
            row = json.loads(line)
            done[row["id"]] = row
    pending = [d for d in docs if done.get(d["id"], {}).get("status") != "downloaded"]
    if limit:
        pending = pending[:limit]
    log(f"docs={len(docs)} done={len(done)} pending={len(pending)}")

    s = requests.Session()
    s.headers["User-Agent"] = UA
    for n, doc in enumerate(pending, 1):
        free_gb = shutil.disk_usage(FILES).free / 1e9
        if free_gb < 3:
            log(f"STOP: only {free_gb:.1f} GB free")
            break
        doc_id = doc["id"]
        row = {"id": doc_id, "title": doc["title"]}
        target = FILES / f"{doc_id}.pdf"
        try:
            r = s.get(f"{BASE}/sumber/{doc_id}", timeout=90)
            if r.status_code != 200:
                row.update(status=f"detail_http_{r.status_code}")
            else:
                soup = BeautifulSoup(r.text, "html.parser")
                h1 = soup.find("h1")
                sub_el = soup.select_one("p.sub")
                sum_el = soup.select_one("p.srcsum")
                row["title"] = h1.get_text(" ", strip=True) if h1 else doc["title"]
                meta = parse_sub(sub_el.get_text(" ", strip=True) if sub_el else "")
                row.update(meta)
                row["summary"] = sum_el.get_text(" ", strip=True) if sum_el else ""
                if target.exists() and target.stat().st_size > 1024:
                    data = target.read_bytes()
                else:
                    pdf = s.get(f"{PDF_BASE}/{doc_id}.pdf", timeout=600, allow_redirects=True)
                    if pdf.status_code != 200 or b"%PDF-" not in pdf.content[:1024]:
                        row.update(status=f"pdf_{pdf.status_code}", bytes=len(pdf.content))
                        data = None
                    else:
                        data = pdf.content
                        target.write_bytes(data)
                if data is not None:
                    pages = len(PdfReader(str(target), strict=False).pages)
                    row.update(
                        status="downloaded",
                        bytes=len(data),
                        pdf_pages=pages,
                        sha256=hashlib.sha256(data).hexdigest(),
                        file=str(target),
                    )
            log(f"{n}/{len(pending)} {row.get('status')} {doc_id} {row.get('bytes', 0) // 1024} KB")
        except Exception as exc:
            row.update(status="error", error=f"{type(exc).__name__}: {exc}")
            log(f"{n}/{len(pending)} ERROR {doc_id} {row['error'][:80]}")
        done[doc_id] = row
        with LEDGER.open("w", encoding="utf-8") as fh:
            for value in done.values():
                fh.write(json.dumps(value, ensure_ascii=False) + "\n")
        time.sleep(pause)
    from collections import Counter
    log("done " + str(Counter(r.get("status") for r in done.values())))


if __name__ == "__main__":
    main()
