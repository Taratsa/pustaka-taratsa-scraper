#!/usr/bin/env python3
"""Build the per-issue manifest for the Khastara newspaper batch (metadata only, offline).

One row per PDF listed in khastara_news/files_<catId>.json, joined to the title's catalogue record in
khastara_news/detail/detail_<catId>.json and to the issue date parsed from the file name
(e.g. Pemandangan_No_207_Tahun_02_1934_12_13_001.pdf -> 1934-12-13, part 001).

Fields are chosen to be complete: every catalogue value that exists is carried, and missing ones are left
absent rather than invented (publisher/language/DDC/call number/subject come only from Perpusnas).
"""
import json, re, urllib.parse
from pathlib import Path

ROOT = Path(__file__).parent / "output" / "langka_colonial"
NEWS = ROOT / "khastara_news"
MON = {m: i + 1 for i, m in enumerate("Januari Februari Maret April Mei Juni Juli Agustus September Oktober November Desember".split())}


def detail(cat):
    p = NEWS / "detail" / f"detail_{cat}.json"
    if not p.exists(): return {}
    return (json.load(open(p)).get("data") or {}).get("detail") or {}


def parse_name(name):
    """-> (date_iso, part, edition_note) parsed from the delivery filename."""
    stem = urllib.parse.unquote(re.sub(r"\.pdf$", "", name, flags=re.I))
    m = re.search(r"(?<!\d)((?:19|18)\d{2})[_-](\d{2})[_-](\d{2})(?!\d)", stem)
    if m:
        date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    else:
        date = None
        m2 = re.search(r"(?<!\d)((?:19|18)\d{2})[_-]([A-Za-z]+)(?:[_-](\d{1,2}))?(?!\d)", stem)
        if m2 and m2.group(2).capitalize() in MON:
            mm = MON[m2.group(2).capitalize()]
            date = f"{m2.group(1)}-{mm:02d}" + (f"-{int(m2.group(3)):02d}" if m2.group(3) else "")
        if not date:                     # "Sin Tit Po 03 April 1937"
            m3 = re.search(r"(?<!\d)(\d{1,2})[ _]+([A-Za-z]+)[ _]+((?:19|18)\d{2})(?!\d)", stem)
            if m3 and m3.group(2).capitalize() in MON:
                date = f"{m3.group(3)}-{MON[m3.group(2).capitalize()]:02d}-{int(m3.group(1)):02d}"
    p = re.search(r"[_-](\d{3})$", stem)
    part = p.group(1) if p else None
    no = re.search(r"[Nn]o[_.\-]?(\d+)", stem)
    return date, part, (no.group(1) if no else None)


def main():
    rows = []
    for fp in sorted(NEWS.glob("files_*.json")):
        cat = fp.stem.split("_", 1)[1]
        d = detail(cat)
        j = json.load(open(fp))
        files = ((j.get("data") or {}).get("files")) or []
        for r in files:
            if (r.get("konten_type") or "").lower() != "pdf" or not r.get("is_file_exist"):
                continue
            url = r["public_file_url"].replace("\\/", "/")
            name = url.split("/")[-1]
            date, part, issue_no = parse_name(name)
            title = d.get("title") or ""
            rows.append({
                "cat": cat, "file_id": r.get("file_id"), "name": name, "url": url,
                "size_text": r.get("all_file_size"), "upload_date": r.get("upload_date"),
                "issue_date": date, "part": part, "issue_no": issue_no,
                # catalogue (Perpusnas) values — carried verbatim, never inferred
                "title": title,
                "display_title": (f"{title}, {date}" if date else title) + (f" (bagian {part})" if part and part != "001" else ""),
                "publisher": d.get("publisher"), "publish_location": d.get("publish_location"),
                "publish_year": d.get("publish_year"), "subject": d.get("subject"),
                "language_code": d.get("language_code"), "language_name": d.get("language_name"),
                "ddc": d.get("ddc"), "call_number": d.get("call_number"),
                "control_number": d.get("control_number"), "bib_id": d.get("bib_id"),
                "physical": d.get("deskripsi_fisik"), "worksheet": d.get("worksheet_name"),
                "source_url": f"https://khastara.perpusnas.go.id/koleksi-digital/detail/?catId={cat}",
            })
    json.dump(rows, open(NEWS / "manifest.json", "w"), ensure_ascii=False, indent=1)
    dated = sum(1 for r in rows if r["issue_date"])
    print(f"rows {len(rows)} | with issue date {dated} ({100*dated/len(rows):.1f}%) | without {len(rows)-dated}")
    print("missing catalogue fields:", {k: sum(1 for r in rows if not r[k]) for k in ("title", "publisher", "publish_location", "subject", "ddc", "call_number", "language_code")})
    nod = [r["name"] for r in rows if not r["issue_date"]][:5]
    print("examples without a parsed date:", nod)


main()
