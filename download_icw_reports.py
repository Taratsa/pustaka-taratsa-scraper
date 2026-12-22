#!/usr/bin/env python3
"""Download ICW annual reports from the precomputed largest Wayback capture.

archive_match.json already holds the largest capture per report (from the full
uncollapsed dokumen/* CDX listing). Wayback drops connections intermittently, so
each file gets several attempts; a file is accepted only when pypdf reads a
positive page count.
"""
from __future__ import annotations

import json
import time
import urllib.parse
from pathlib import Path
from urllib.request import Request, urlopen

import pypdf

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "antikorupsi_laporan_akhir_tahun"
FILES = OUT / "files"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"


def pages(path: Path) -> int:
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
        if dest.exists() and pages(dest) > 0:
            report.append({**r, "status": "cached", "pages": pages(dest), "size": dest.stat().st_size})
            print(year, "cached", pages(dest), flush=True)
            continue
        a = r["archive"]
        url = f"https://web.archive.org/web/{a['ts']}id_/{urllib.parse.quote(a['url'], safe=':/%')}"
        ok = False
        for attempt in range(6):
            try:
                with urlopen(Request(url, headers={"User-Agent": UA}), timeout=900) as resp:
                    data = resp.read()
            except Exception as exc:  # noqa: BLE001
                print(f"  {year} attempt {attempt + 1}: {exc}", flush=True)
                time.sleep(20 + 15 * attempt)
                continue
            dest.write_bytes(data)
            p = pages(dest)
            if p:
                report.append({**r, "status": "ok", "pages": p, "size": len(data), "capture": a})
                print(year, "ok", p, "pages", len(data), "bytes", flush=True)
                ok = True
                break
            print(f"  {year} attempt {attempt + 1}: unreadable {len(data)} bytes", flush=True)
            time.sleep(10)
        if not ok:
            report.append({**r, "status": "failed"})
            print(year, "FAILED", flush=True)
        time.sleep(6)
    json.dump(report, open(OUT / "download_manifest.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"ok": sum(1 for x in report if x["status"] in ("ok", "cached")), "of": len(report)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
