#!/usr/bin/env python3
"""Pick the largest Wayback capture per ICW report, then download and validate.

The collapsed CDX list returns one row per URL, which hid larger captures (the
2020 report has a 1.0 MB and a 32.9 MB capture). Query each URL uncollapsed,
take the biggest, download it, and require a readable PDF with a real page count.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
from pathlib import Path
from urllib.request import Request, urlopen

import pypdf

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "antikorupsi_laporan_akhir_tahun"
FILES = OUT / "files"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"


def cdx(url: str) -> list[tuple[int, str, str]]:
    q = ("https://web.archive.org/cdx/search/cdx?output=json&filter=statuscode:200"
         "&filter=mimetype:application/pdf&fl=original,timestamp,length&url=" + urllib.parse.quote(url, safe="/:*%._-"))
    for attempt in range(4):
        try:
            with urlopen(Request(q, headers={"User-Agent": UA}), timeout=120) as r:
                data = json.load(r)
            return [(int(x[2] or 0), x[1], x[0]) for x in data[1:]]
        except Exception as exc:  # noqa: BLE001
            print(f"  cdx retry {attempt + 1}: {exc}", flush=True)
            time.sleep(15 * (attempt + 1))
    return []


def valid(path: Path) -> int:
    try:
        return len(pypdf.PdfReader(str(path), strict=False).pages)
    except Exception:  # noqa: BLE001
        return 0


def main() -> int:
    rows = json.load(open(OUT / "archive_match.json", encoding="utf-8"))
    report = []
    for r in rows:
        year = r["report_year"]
        dest = FILES / f"{year}_Laporan_Akhir_Tahun_ICW.pdf"
        if dest.exists() and valid(dest) > 0:
            report.append({**r, "status": "ok-cached", "pages": valid(dest), "size": dest.stat().st_size})
            print(year, "cached ok", valid(dest), "pages", flush=True)
            continue
        caps = cdx(r["file_url"])
        caps.sort(reverse=True)  # largest archive record first
        got = None
        for length, ts, orig in caps:
            url = f"https://web.archive.org/web/{ts}id_/{urllib.parse.quote(orig, safe=':/%')}"
            try:
                with urlopen(Request(url, headers={"User-Agent": UA}), timeout=600) as resp:
                    data = resp.read()
            except Exception as exc:  # noqa: BLE001
                print(f"  {year} {ts} fetch failed: {exc}", flush=True)
                continue
            dest.write_bytes(data)
            pages = valid(dest)
            if pages:
                got = {"ts": ts, "orig": orig, "size": len(data), "pages": pages, "archive_length": length}
                break
            print(f"  {year} {ts} unusable ({len(data)} bytes)", flush=True)
            time.sleep(5)
        if got:
            report.append({**r, "status": "ok", "capture": got, "size": got["size"], "pages": got["pages"]})
            print(year, "ok", got["pages"], "pages", got["size"], "bytes", flush=True)
        else:
            report.append({**r, "status": "failed"})
            print(year, "FAILED", flush=True)
        time.sleep(8)
    json.dump(report, open(OUT / "download_manifest.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    ok = sum(1 for r in report if r["status"].startswith("ok"))
    print(json.dumps({"ok": ok, "of": len(report)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
