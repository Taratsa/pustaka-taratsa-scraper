#!/usr/bin/env python3
"""Match the Khastara issue PDFs to the Langka catalogue records (metadata only, offline).

Langka record -> (catId, issue date) parsed from kv['Tanggal'] (Indonesian or ISO).
Khastara file  -> (catId, issue date) parsed from the delivery filename (already done in the manifest).

A Langka record matches every Khastara PDF that shares its catId and date (a multi-part scan of one issue has
several PDFs with the same date). Output: khastara_news/matched.json — one row per file that belongs to a Langka
record, plus a report of Langka records with no file and files with no Langka record.
"""
import json, re
from pathlib import Path

ROOT = Path(__file__).parent / "output" / "langka_colonial"
NEWS = ROOT / "khastara_news"
MON = {m.lower(): i + 1 for i, m in enumerate(
    "Januari Februari Maret April Mei Juni Juli Agustus September Oktober November Desember".split())}
MON.update({"jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "agu": 8, "agt": 8, "sep": 9, "okt": 10, "nov": 11, "des": 12})


def iso_from_text(s):
    s = (s or "").strip()
    if not s: return None
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m: return s
    m = re.fullmatch(r"(\d{4})-(\d{2})", s)
    if m: return s
    m = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", s)      # 13 Desember 1934
    if m and m.group(2).lower() in MON:
        return f"{m.group(3)}-{MON[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    m = re.fullmatch(r"([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})", s)     # Desember 13, 1934
    if m and m.group(1).lower() in MON:
        return f"{m.group(3)}-{MON[m.group(1).lower()]:02d}-{int(m.group(2)):02d}"
    m = re.fullmatch(r"(\d{4})", s)
    return m.group(1) if m else None


def mb_of(text):
    m = re.match(r"([\d.]+)\s*(KB|MB|GB)", text or "")
    return round(float(m.group(1)) * {"KB": 1 / 1024, "MB": 1, "GB": 1024}[m.group(2)], 2) if m else 0.0


def main():
    rows = json.load(open(NEWS / "manifest.json"))
    D = [json.loads(l) for l in open(ROOT / "detail.jsonl")]

    langka = {}
    for d in D:
        u = d.get("source_url") or ""
        if "khastara" not in u: continue
        cat = re.search(r"catId=(\d+)", u).group(1)
        iso = iso_from_text(d["kv"].get("Tanggal") or "")
        langka.setdefault((cat, iso), []).append(d["id"])

    dated = sum(1 for (c, i) in langka if i)
    print(f"Langka records: {sum(len(v) for v in langka.values())} across {len(langka)} (catId,date) keys; "
          f"{dated} keys carry a date")

    by_key = {}
    for r in rows:
        by_key.setdefault((r["cat"], r["issue_date"]), []).append(r)

    matched, unmatched_records, no_file_keys = [], 0, []
    for (cat, iso), ids in langka.items():
        files = by_key.get((cat, iso)) or []
        if not files:
            no_file_keys.append((cat, iso, len(ids))); unmatched_records += len(ids); continue
        for f in files:
            matched.append({**f, "mb": mb_of(f.get("size_text")), "langka_ids": ids})

    covered_ids = {i for m in matched for i in m["langka_ids"]}
    total_mb = sum(float(re.match(r"([\d.]+)\s*(KB|MB|GB)", m["size_text"] or "0 MB").group(1)) *
                   {"KB": 1 / 1024, "MB": 1, "GB": 1024}[re.match(r"([\d.]+)\s*(KB|MB|GB)", m["size_text"] or "0 MB").group(2)]
                   if re.match(r"([\d.]+)\s*(KB|MB|GB)", m["size_text"] or "") else 0 for m in matched)

    print(f"matched files: {len(matched)} (~{total_mb/1024:.1f} GB) covering {len(covered_ids)} Langka records "
          f"({100*len(covered_ids)/sum(len(v) for v in langka.values()):.1f}%)")
    print(f"Langka records with no Khastara file: {unmatched_records} in {len(no_file_keys)} (catId,date) keys")
    from collections import Counter
    print("no-file keys by cat:", Counter(c for c, _, _ in no_file_keys).most_common(6))
    print("examples of no-file keys:", no_file_keys[:6])

    json.dump(matched, open(NEWS / "matched.json", "w"), ensure_ascii=False, indent=1)
    json.dump(no_file_keys, open(NEWS / "langka_unmatched_keys.json", "w"), ensure_ascii=False, indent=1)
    print("wrote matched.json / langka_unmatched_keys.json")


main()
