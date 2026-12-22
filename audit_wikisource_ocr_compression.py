#!/usr/bin/env python3
"""Audit prepared Wikisource PDFs for OCR-oriented recompression."""
from __future__ import annotations
import json, subprocess, statistics, re
from pathlib import Path
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output/wikisource_indeks_terbitan_berkala"
PREP = OUT / "prepare_manifest.jsonl"
AUDIT = OUT / "ocr_compression_audit.jsonl"

def latest_prepared():
    out = {}
    for line in PREP.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("status") == "prepared":
            out[row["index_title"]] = row
    return out

def probe_text(path, page_count):
    reader = PdfReader(str(path), strict=False)
    pages = sorted({0, max(0, page_count // 2), max(0, page_count - 1)})
    chars = []
    for no in pages:
        try:
            chars.append(len((reader.pages[no].extract_text() or "").strip()))
        except Exception:
            chars.append(-1)
    return chars

def probe_images(path):
    p = subprocess.run(["pdfimages", "-list", str(path)], capture_output=True, text=True, check=False)
    lines = p.stdout.splitlines()
    images = []
    for line in lines:
        if not line.strip() or line.startswith("page ") or line.startswith("---"):
            continue
        fields = line.split()
        if len(fields) < 14 or not fields[0].isdigit():
            continue
        try:
            images.append({
                "page": int(fields[0]), "type": fields[2], "width": int(fields[3]),
                "height": int(fields[4]), "x_ppi": float(fields[12]), "y_ppi": float(fields[13]),
                "size": fields[14],
            })
        except (ValueError, IndexError):
            continue
    return images

def main():
    rows = []
    for row in latest_prepared().values():
        if row.get("compress_dpi") is not None:
            continue
        path = Path(row["prepared_path"])
        reader = PdfReader(str(path), strict=False)
        page_count = len(reader.pages)
        text_chars = probe_text(path, page_count)
        images = probe_images(path)
        ppis = [x["x_ppi"] for x in images if x["x_ppi"] > 0]
        rows.append({
            "index_title": row["index_title"], "title": row["title"],
            "path": str(path), "bytes": path.stat().st_size, "pages": page_count,
            "text_chars": text_chars, "text_layer": any(x > 20 for x in text_chars),
            "image_count": len(images), "image_ppi_min": min(ppis) if ppis else None,
            "image_ppi_median": statistics.median(ppis) if ppis else None,
            "image_ppi_max": max(ppis) if ppis else None,
            "image_types": sorted({x["type"] for x in images}),
        })
    with AUDIT.open("w", encoding="utf-8") as fh:
        for row in sorted(rows, key=lambda x: x["title"]):
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    text = [x for x in rows if x["text_layer"]]
    scans = [x for x in rows if not x["text_layer"]]
    print(f"rows={len(rows)} text_layer={len(text)} scans={len(scans)}")
    for label, group in (("text", text), ("scan", scans)):
        if not group:
            continue
        ppis = [x["image_ppi_median"] for x in group if x["image_ppi_median"]]
        print(label, "bytes_median", int(statistics.median(x["bytes"] for x in group)),
              "pages_median", statistics.median(x["pages"] for x in group),
              "ppi_median", statistics.median(ppis) if ppis else None,
              "over_20mb", sum(x["bytes"] > 20_000_000 for x in group))
    print("audit", AUDIT)

if __name__ == "__main__":
    main()
