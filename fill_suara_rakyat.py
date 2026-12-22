#!/usr/bin/env python3
"""Download the missing Suara Rakyat issues from marxists.org and prepare them."""
from __future__ import annotations

import html
import json
import re
import time
from pathlib import Path
from urllib.parse import quote, urljoin
from urllib.request import Request, urlopen

import pypdf

from pustaka.pdf import embed_pdf_metadata

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "marxists_gaps"
RAW = OUT / "suara_raw"
PREP = OUT / "suara_prepared"
BASE = "https://www.marxists.org/indonesia/indones/Suara%20Rakyat/"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"

MONTHS = {
    "Januari": 1, "Februari": 2, "Maret": 3, "April": 4, "Mei": 5, "Juni": 6,
    "Juli": 7, "Agustus": 8, "September": 9, "Oktober": 10, "November": 11, "Desember": 12,
}


def fetch(url: str, timeout: int = 300) -> bytes:
    with urlopen(Request(url, headers={"User-Agent": UA}), timeout=timeout) as r:
        return r.read()


def issues() -> list[dict]:
    raw = fetch(BASE + "index.htm").decode("utf-8", "replace")
    out = []
    year = ""
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", raw, re.S | re.I):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)
        if not tds:
            continue
        cell0 = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", tds[0]))).strip()
        if re.fullmatch(r"\d{4}", cell0):
            year = cell0
        anchors = re.findall(r'<a[^>]+href="([^"]+\.pdf)"[^>]*>(.*?)</a>', tr, re.S | re.I)
        if not anchors or not year:
            continue
        href, txt = anchors[0]
        label = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", txt))).strip()
        m = re.match(r"(.+?)\s*\(Tahun ke (\d+), No\. ([\d-]+)\)", label)
        if not m:
            print("unparsed label:", label, flush=True)
            continue
        datepart, tahun, no = m.groups()
        datepart = re.sub(r"\s+", " ", datepart).strip()
        dm = re.match(r"(\d{1,2})(?:\s+([A-Za-z]+))?(?:\s+dan\s+(\d{1,2})\s+([A-Za-z]+))?$", datepart)
        if not dm:
            print("unparsed date:", datepart, flush=True)
            continue
        d1, mon1, d2, mon2 = dm.groups()
        month = mon1 or mon2
        if month not in MONTHS:
            print("unknown month:", datepart, flush=True)
            continue
        date = f"{year}-{MONTHS[month]:02d}-{int(d1):02d}"
        title = f"Suara Rakyat, {datepart} {year} (Tahun ke {tahun}, No. {no})"
        out.append({
            "date": date,
            "label": label,
            "title": re.sub(r"\s+", " ", title),
            "tahun": tahun,
            "no": no,
            "url": urljoin(BASE, href),
        })
    return out


def main() -> int:
    RAW.mkdir(parents=True, exist_ok=True)
    PREP.mkdir(parents=True, exist_ok=True)
    existing = {r["title"] for r in json.load(open(OUT / "existing_suara.json", encoding="utf-8"))}
    rows = [x for x in issues() if x["title"] not in existing]
    print("to fetch", len(rows), "of", len(issues()), flush=True)
    manifest = []
    for i, x in enumerate(rows, 1):
        name = x["date"] + "_" + x["no"].replace("-", "-") + ".pdf"
        raw_path = RAW / name
        if not raw_path.exists():
            data = fetch(x["url"])
            if not data.startswith(b"%PDF"):
                print("NOT PDF", x["url"], data[:20], flush=True)
                continue
            raw_path.write_bytes(data)
            time.sleep(1.5)
        try:
            pages = len(pypdf.PdfReader(str(raw_path), strict=False).pages)
        except Exception as exc:  # noqa: BLE001
            print("unreadable", name, exc, flush=True)
            continue
        if pages <= 0:
            print("zero pages", name, flush=True)
            continue
        dst = PREP / name
        dst.write_bytes(raw_path.read_bytes())
        description = (
            f"{x['title']}. "
            f"Surat kabar Partai Komunis Indonesia. Sumber: {x['url']} "
            f"Atribusi: Partai Komunis Indonesia (PKI); digitalisasi oleh Marxists Internet Archive."
        )
        embed_pdf_metadata(
            str(dst),
            title=x["title"],
            author="PKI",
            subject=description,
            keywords=f"Suara Rakyat, PKI, Partai Komunis Indonesia, {x['date'][:4]}, surat kabar",
            publisher="[s.n.]",
            publication_date=x["date"],
            description=description,
            write_xmp=True,
            backup=False,
        )
        manifest.append({**x, "file": str(dst), "pages": pages, "bytes": dst.stat().st_size,
                         "description": description})
        print(f"{i}/{len(rows)} {x['date']} {pages}p", flush=True)
    json.dump(manifest, open(OUT / "suara_manifest.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("prepared", len(manifest))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
