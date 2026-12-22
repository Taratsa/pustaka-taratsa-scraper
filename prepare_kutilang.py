#!/usr/bin/env python3
"""Prepare Majalah Kutilang / Suropati / Waspada PDFs for Pustaka Taratsa.

Metadata comes from each magazine's OWN masthead/colophon (read off the page
images), not from the digitising source. 19651966perpustakaanonline (Redi
Murti) is recorded as the digital source only.

Output: output/majalah_kutilang_gdrive/prepared/<name>.pdf + manifest.jsonl
"""
from __future__ import annotations

import calendar
import json
import os
import re
import shutil
import unicodedata

from pustaka.pdf import embed_pdf_metadata
from datetime import date
from pathlib import Path

from pypdf import PdfReader, PdfWriter

HERE = Path(__file__).resolve().parent
BASE = HERE / "output" / "majalah_kutilang_gdrive"
PREP = BASE / "prepared"
MANIFEST = BASE / "prepare_manifest.jsonl"

DRIVE_FOLDER = "https://drive.google.com/drive/folders/1W1wOMxFc3WTu7s9hcfz6TRy5o93tIsP0"

IMPRINTS = {
    "Kutilang": {
        "magazine": "Kutilang",
        "author": "Jajasan Res Publika",
        "publisher": "Jajasan Res Publika",
        "publisher_place": "Djakarta",
        "language": "ind",
        "editor": "S. Rukiah",
        "responsible": "Erilen Rusmint",
        "distributor": "Jajasan Kebudajaan Sadar",
    },
    "Suropati": {
        "magazine": "Suropati",
        "author": "C.V. Hayam Wuruk",
        "publisher": "C.V. Hayam Wuruk",
        "publisher_place": "Surabaja",
        "language": "ind",
        "editor": "Abdul Manan",
        "responsible": "",
        "distributor": "",
    },
    "Waspada": {
        "magazine": "Waspada",
        "author": "Jajasan Penerbitan Pesat",
        "publisher": "Jajasan Penerbitan Pesat",
        "publisher_place": "Jogjakarta",
        "language": "jav",
        "editor": "M.I. Sajoeti",
        "responsible": "Marlan",
        "distributor": "",
    },
}

MONTHS = {
    "DJANUARI": 1, "DJAN": 1, "JANUARI": 1,
    "FEBRUARI": 2, "PEBRUARI": 2, "FEB": 2, "PEBR": 2,
    "MARET": 3, "MAR": 3,
    "APRIL": 4, "APR": 4,
    "MEI": 5,
    "DJUNI": 6, "JUNI": 6, "DJUN": 6,
    "DJULI": 7, "JULI": 7, "DJUL": 7,
    "AGUSTUS": 8, "AGT": 8,
    "SEPTEMBER": 9, "SEPT": 9, "SEP": 9,
    "OKTOBER": 10, "OKT": 10,
    "NOVEMBER": 11, "NOPEMBER": 11, "NOV": 11,
    "DESEMBER": 12, "DES": 12,
}
MONTH_NAME = {1: "Januari", 2: "Februari", 3: "Maret", 4: "April", 5: "Mei", 6: "Juni",
              7: "Juli", 8: "Agustus", 9: "September", 10: "Oktober", 11: "November",
              12: "Desember"}

ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8}


def _safe_date(year: int, month: int, day: int) -> str:
    """Clamp impossible printed dates (e.g. 30 Februari) to the month's last day."""
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last)).isoformat()


def fold(s: str) -> str:
    s = (s.replace("\u2013", "-").replace("\u2014", "-").replace("\u2018", "'")
          .replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"'))
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def parse_kutilang(stem: str) -> dict:
    """KUTILANG TAHUN KE IV NO 13, 15 DJULI 1964"""
    m = re.search(r"TAHUN KE[-\s]*([IVX]+)\s+NO\s+([0-9]+(?:-[0-9]+)?),\s*"
                  r"(?:([0-9]{1,2})-)?([0-9]{1,2})\s+([A-Z]+)\s+([0-9]{4})", stem)
    if not m:
        raise ValueError(f"unparsed Kutilang filename: {stem}")
    roman, issue, day2, day1, mon, year = m.groups()
    mon_n = MONTHS[mon]
    issue_label = issue.replace("-", "-")
    day_label = f"{day2}-{day1}" if day2 else day1
    start_day = int(day2 or day1)          # a "5-20 Juli" issue dates from the 5th
    pubdate = _safe_date(int(year), mon_n, start_day)
    return {
        "vol": ROMAN[roman],
        "vol_label": roman,
        "issue": issue_label,
        "date_printed": f"{day_label} {MONTH_NAME[mon_n]} {year}",
        "pubdate": pubdate,
        "month_printed": mon,
    }


def parse_suropati(stem: str) -> dict:
    """SUROPATI TH KE I, 30 SEPTEMBER 1954"""
    m = re.search(r"TH\.?\s*KE\s*([IVX]+),?\s*([0-9]{1,2})\s+([A-Z]+)\s+([0-9]{4})", stem)
    if not m:
        raise ValueError(f"unparsed Suropati filename: {stem}")
    roman, day, mon, year = m.groups()
    mon_n = MONTHS[mon]
    return {
        "vol": ROMAN[roman],
        "vol_label": roman,
        "issue": "22",           # printed in the cover badge
        "date_printed": f"{int(day)} {MONTH_NAME[mon_n]} {year}",
        "pubdate": _safe_date(int(year), mon_n, int(day)),
        "month_printed": mon,
    }


def parse_waspada(stem: str) -> dict:
    """KALAWARTA WASPADA 15 MEI 1964"""
    m = re.search(r"([0-9]{1,2})\s+([A-Z]+)\s+([0-9]{4})", stem)
    if not m:
        raise ValueError(f"unparsed Waspada filename: {stem}")
    day, mon, year = m.groups()
    mon_n = MONTHS[mon]
    return {
        "vol": 12,               # TAUN KA-XII
        "vol_label": "XII",
        "issue": "20",           # printed on the cover
        "date_printed": f"{int(day)} {MONTH_NAME[mon_n]} {year}",
        "pubdate": _safe_date(int(year), mon_n, int(day)),
        "month_printed": mon,
    }


def build_row(path: Path) -> dict:
    stem = path.stem
    if stem.upper().startswith("KUTILANG"):
        series, parsed = "Kutilang", parse_kutilang(stem)
    elif stem.upper().startswith("SUROPATI"):
        series, parsed = "Suropati", parse_suropati(stem)
    elif stem.upper().startswith("KALAWARTA"):
        series, parsed = "Waspada", parse_waspada(stem)
    else:
        raise ValueError(f"unknown series: {stem}")

    imp = IMPRINTS[series]
    vol = parsed["vol"]
    vol_label = parsed["vol_label"]
    issue = parsed["issue"]
    date_printed = parsed["date_printed"]

    if series == "Waspada":
        title = f"Waspada (Kalawarta Umum Basa Djawa) Taun Ka-XII No. {issue}, {date_printed}"
    else:
        title = f"{series} Tahun Ke-{vol_label} No. {issue}, {date_printed}"

    note = ""
    pubdate = parsed["pubdate"]
    # e.g. "30 Februari 1965" is printed on the cover but never existed in the
    # calendar: keep the printed date in the title, clamp the date field.
    printed_day = int(re.match(r"(\d+)", date_printed).group(1))
    y, m = int(pubdate[:4]), int(pubdate[5:7])
    if printed_day > calendar.monthrange(y, m)[1]:
        note = (f"Tanggal terbit tercetak {date_printed} (tidak ada di kalender); "
                f"field tanggal memakai {pubdate}.")

    desc_parts = [
        f"Majalah {series}"
        + (" (kalawarta basa Djawa)" if series == "Waspada" else "")
        + f", Tahun Ke-{vol_label} No. {issue}, {date_printed}.",
    ]
    if imp["editor"]:
        label = "Pemimpin Redaksi" if series == "Suropati" else ("Pangarsa Redaksi" if series == "Waspada" else "Pengasuh")
        desc_parts.append(f"{label}: {imp['editor']}.")
    if imp["responsible"]:
        desc_parts.append(f"Penanggungjawab: {imp['responsible']}.")
    if imp["distributor"]:
        desc_parts.append(f"Distributor: {imp['distributor']}.")
    desc_parts.append(f"Penerbit: {imp['publisher']}, {imp['publisher_place']}.")
    if note:
        desc_parts.append(note)
    desc_parts.append(
        "Sumber digital: arsip 19651966perpustakaanonline (Redi Murti); "
        f"berkas Google Drive {DRIVE_FOLDER}"
    )
    description = " ".join(desc_parts)

    if series == "Kutilang":
        kw = ["Kutilang", "Majalah anak-anak", "Sastra anak Indonesia", "1962-1965"]
    elif series == "Suropati":
        kw = ["Suropati", "Majalah", "1954", "Surabaja"]
    else:
        kw = ["Waspada", "Kalawarta basa Djawa", "Majalah Jawa", "1964", "Jogjakarta"]

    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", fold(f"{series}_Tahun_Ke-{vol_label}_No_{issue}_{date_printed}"))
    safe = re.sub(r"_+", "_", safe).strip("_")

    return {
        "source_path": str(path),
        "series": series,
        "title": fold(title),
        "title_display": title,
        "author": fold(imp["author"]),
        "publisher": fold(imp["publisher"]),
        "publisher_place": imp["publisher_place"],
        "date": pubdate,
        "date_printed": date_printed,
        "date_note": note,
        "language": imp["language"],
        "volume": vol,
        "issue": issue,
        "description": description,
        "keywords": kw,
        "rights": (f"Hak cipta milik {imp['publisher']}. Digunakan dengan dasar "
                   "penggunaan wajar (fair use) untuk arsip nirlaba Pustaka Taratsa."),
        "prepared_name": safe + ".pdf",
    }


def add_xmp_extras(path: Path, row: dict) -> None:
    """Inject dc:language / dc:rights / dc:source into the XMP packet.

    embed_pdf_metadata() has no language or rights argument, and Calibre only
    records a book's language if the file declares it.
    """
    import html as htmlmod
    reader = PdfReader(str(path))
    writer = PdfWriter(clone_from=reader)
    writer.add_metadata({"/Rights": row["rights"]})
    md = writer._root_object.get("/Metadata")
    if md is not None:
        xmp = md.get_object().get_data().decode("utf-8", "replace")
        extra = (
            f'<dc:language><rdf:Bag><rdf:li>{htmlmod.escape(row["language"])}</rdf:li></rdf:Bag></dc:language>'
            f'<dc:rights><rdf:Alt><rdf:li xml:lang="x-default">{htmlmod.escape(row["rights"])}</rdf:li></rdf:Alt></dc:rights>'
            f'<dc:source>{htmlmod.escape(DRIVE_FOLDER)}</dc:source>'
        )
        if "</rdf:Description>" in xmp:
            md.get_object().set_data(xmp.replace("</rdf:Description>", extra + "</rdf:Description>", 1).encode("utf-8"))
    tmp = path.with_suffix(".x.tmp")
    with open(tmp, "wb") as fh:
        writer.write(fh)
    os.replace(tmp, path)


def embed(row: dict) -> dict:
    src = Path(row["source_path"])
    dst = PREP / row["prepared_name"]
    shutil.copyfile(src, dst)
    pages_in = len(PdfReader(str(src), strict=False).pages)
    embed_pdf_metadata(
        str(dst),
        title=row["title"],
        author=row["author"],
        subject="; ".join(row["keywords"]),
        keywords="; ".join(row["keywords"]),
        publisher=row["publisher"],
        publication_date=row["date"],
        description=row["description"],
        write_xmp=True,
    )
    add_xmp_extras(dst, row)

    back = PdfReader(str(dst), strict=False)
    meta = back.metadata or {}
    xmp = back.xmp_metadata
    return {
        "pages_in": pages_in,
        "pages_out": len(back.pages),
        "title": meta.get("/Title"),
        "author": meta.get("/Author"),
        "publisher": meta.get("/Publisher"),
        "keywords": meta.get("/Keywords"),
        "rights": meta.get("/Rights"),
        "date": meta.get("/Date"),
        "xmp_language": list(xmp.dc_language) if xmp and xmp.dc_language else [],
        "xmp_title": bool(xmp and xmp.dc_title),
        "bytes": dst.stat().st_size,
    }


def main() -> int:
    PREP.mkdir(parents=True, exist_ok=True)
    paths = sorted(p for p in BASE.rglob("*.pdf") if PREP not in p.parents)
    rows, problems = [], []
    seen_titles = {}
    for p in paths:
        try:
            row = build_row(p)
        except Exception as exc:
            problems.append(str(exc))
            continue
        key = row["title"].casefold()
        if key in seen_titles:
            problems.append(f"DUPLICATE TITLE: {row['title']} vs {seen_titles[key]}")
        seen_titles[key] = row["source_path"]
        checks = embed(row)
        row["prepared_path"] = str(PREP / row["prepared_name"])
        row["pages"] = checks["pages_out"]
        row["bytes"] = checks["bytes"]
        row["verify"] = checks
        rows.append(row)

    with open(MANIFEST, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"prepared {len(rows)} files, problems {len(problems)}")
    for p in problems:
        print("  PROBLEM:", p)
    bad = [r for r in rows if r["verify"]["pages_in"] != r["verify"]["pages_out"]
           or not r["verify"]["title"] or not r["verify"]["author"]
           or not r["verify"]["xmp_language"] or not r["verify"]["date"]]
    print("verify failures:", len(bad))
    for r in bad:
        print("  BAD:", r["title"], r["verify"])
    print(f"max bytes: {max(r['bytes'] for r in rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())