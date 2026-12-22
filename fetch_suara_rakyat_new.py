#!/usr/bin/env python3
"""Fetch the 16 Suara Rakyat issues on marxists.org that Pustaka does not hold.

Titles mirror the 10 existing Pustaka records exactly
("Suara Rakyat, 16 Maret 1921 (Tahun ke 4, No. 5)") so a future exact-title
check finds them. robots: marxists.org allows /indonesia and /history/indonesia
with Crawl-delay: 1.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

import requests
from pypdf import PdfReader

OUT = Path("output/langka_similar/marxists")
OUT.mkdir(parents=True, exist_ok=True)
UA = "PustakaTaratsa-Archiver/1.0 (+https://pustaka.taratsa.id; non-commercial digital library)"
BASE = "https://www.marxists.org/indonesia/indones/Suara%20Rakyat/"
MANIFEST = OUT / "manifest.jsonl"

MONTHS = ["", "Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli",
          "Agustus", "September", "Oktober", "November", "Desember"]


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


def main() -> None:
    idx = json.load(open("output/langka_similar/suara_rakyat_index.json", encoding="utf8"))
    dd = json.load(open("output/langka_similar/suara_rakyat_dedupe.json"))
    new = set(dd["new"])
    todo = [i for i in idx if i["iso"] in new]
    s = requests.Session()
    s.headers["User-Agent"] = UA
    done = {}
    if MANIFEST.exists():
        for line in MANIFEST.open(encoding="utf-8"):
            row = json.loads(line)
            done[row["iso"]] = row
    log(f"targets={len(todo)} done={len(done)}")
    for n, item in enumerate(todo, 1):
        iso = item["iso"]
        if done.get(iso, {}).get("status") == "downloaded":
            continue
        y, m, d = iso.split("-")
        label = item["label"]                     # "16 Maret (Tahun ke 4, No. 5)"
        m2 = re.match(r"(.+?)\s*\((Tahun ke \d+, No\. [^)]+)\)", label)
        day_label = m2.group(1) if m2 else f"{int(d)} {MONTHS[int(m)]}"
        nomor = m2.group(2) if m2 else ""
        title = f"Suara Rakyat, {day_label} {y} ({nomor})" if nomor else f"Suara Rakyat, {day_label} {y}"
        url = BASE + item["href"]
        row = {"iso": iso, "title": title, "url": url, "label": label}
        target = OUT / f"{iso}.pdf"
        try:
            if target.exists() and target.stat().st_size > 2048:
                data = target.read_bytes()
            else:
                r = s.get(url, timeout=600)
                if r.status_code != 200 or b"%PDF-" not in r.content[:1024]:
                    row.update(status=f"http_{r.status_code}", bytes=len(r.content))
                    data = None
                else:
                    data = r.content
                    target.write_bytes(data)
            if data is not None:
                pages = len(PdfReader(str(target), strict=False).pages)
                row.update(status="downloaded", bytes=len(data), pdf_pages=pages,
                           sha256=hashlib.sha256(data).hexdigest(), file=str(target))
            log(f"{n}/{len(todo)} {row.get('status')} {iso} {row.get('bytes', 0) // 1024} KB {title}")
        except Exception as exc:
            row.update(status="error", error=f"{type(exc).__name__}: {exc}")
            log(f"{n}/{len(todo)} ERROR {iso} {exc}")
        done[iso] = row
        with MANIFEST.open("w", encoding="utf-8") as fh:
            for v in done.values():
                fh.write(json.dumps(v, ensure_ascii=False) + "\n")
        time.sleep(1.0)
    from collections import Counter
    log("done " + str(Counter(r.get("status") for r in done.values())))


if __name__ == "__main__":
    main()
