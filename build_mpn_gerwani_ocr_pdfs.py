#!/usr/bin/env python3
"""Build text-only PDFs from MPN's robots-allowed SIDAK OCR pages.

The source scan URLs are not fetched: MPN robots.txt disallows
/arsip/storage/resize/. Each output is explicitly labelled as an OCR
transcription and carries the allowed MPN page URL, Langka ID, and CC licence.
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from pustaka.pdf import embed_pdf_metadata

OUT = ROOT / "output" / "langka_gerwani"
SRC = OUT / "mpn_allowed_ocr.jsonl"
PDF_DIR = OUT / "mpn_ocr_pdfs"
META = OUT / "mpn_ocr_pdf_manifest.jsonl"
PDF_DIR.mkdir(parents=True, exist_ok=True)


def safe_name(text: str) -> str:
    value = re.sub(r"[^A-Za-z0-9._-]+", "_", text or "record")
    return value.strip("._")[:100] or "record"


def render_pdf(row: dict, target: Path) -> None:
    title = row.get("langka_title") or row.get("name") or row["record_id"]
    ocr = row.get("ocr") or ""
    source_page = row.get("page_url") or ""
    source_detail = row.get("langka_source_url") or ""
    licence = row.get("license") or "http://creativecommons.org/licenses/by-nc-sa/4.0/"
    metadata_html = (
        f"<h1>{html.escape(title)}</h1>"
        "<div class='meta'>"
        f"<p><b>Rekaman Langka:</b> {html.escape(row.get('record_id') or '')}</p>"
        f"<p><b>Nama terbitan:</b> {html.escape(row.get('name') or '')}</p>"
        f"<p><b>Tanggal:</b> {html.escape(row.get('date') or row.get('langka_date') or '')}</p>"
        f"<p><b>Halaman:</b> {html.escape(row.get('page') or '')}</p>"
        f"<p><b>Sumber MPN/SIDAK:</b> <a href='{html.escape(source_page, quote=True)}'>{html.escape(source_page)}</a></p>"
        f"<p><b>Tautan Langka:</b> {html.escape(source_detail)}</p>"
        f"<p><b>Lisensi halaman:</b> <a href='{html.escape(licence, quote=True)}'>{html.escape(licence)}</a></p>"
        "<p><b>Format:</b> transkripsi OCR teks; gambar scan asli tidak disertakan.</p>"
        "<p><b>Catatan akses:</b> gambar sumber berada pada jalur yang dilarang MPN robots.txt; "
        "OCR diambil dari halaman SIDAK yang diizinkan.</p>"
        "</div><hr><h2>Transkripsi OCR</h2>"
    )
    body = "\n".join(html.escape(line) for line in ocr.splitlines())
    if not body:
        body = html.escape(ocr)
    document = f"""<!doctype html>
<html lang='id'><head><meta charset='utf-8'><style>
@page {{ size: A4; margin: 18mm 17mm 18mm 17mm; }}
body {{ font-family: 'Noto Sans', 'DejaVu Sans', sans-serif; font-size: 10.5pt; line-height: 1.35; color: #111; }}
h1 {{ font-size: 18pt; margin: 0 0 8pt; }}
h2 {{ font-size: 13pt; margin-top: 14pt; }}
.meta {{ font-size: 8.5pt; color: #333; }}
.meta p {{ margin: 2pt 0; }}
.meta a {{ color: #0645ad; overflow-wrap: anywhere; }}
.ocr {{ white-space: pre-wrap; word-break: normal; }}
</style></head><body>{metadata_html}<div class='ocr'>{body}</div></body></html>"""
    with tempfile.TemporaryDirectory(prefix="mpn-ocr-") as tmp:
        source = Path(tmp) / "record.html"
        source.write_text(document, encoding="utf-8")
        cmd = [
            "/usr/bin/chromium",
            "--headless",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-dev-shm-usage",
            "--no-pdf-header-footer",
            f"--print-to-pdf={target}",
            "--run-all-compositor-stages-before-draw",
            "--virtual-time-budget=1000",
            source.as_uri(),
        ]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=180)


def main() -> None:
    rows = [json.loads(line) for line in SRC.open(encoding="utf-8")]
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    if limit:
        rows = rows[:limit]
    output = []
    for number, row in enumerate(rows, 1):
        title = row.get("langka_title") or row.get("name") or row["record_id"]
        target = PDF_DIR / f"{row['record_id']}_{safe_name(title)}.pdf"
        if not target.exists():
            render_pdf(row, target)
        reader = PdfReader(str(target), strict=False)
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
        if len(reader.pages) < 1 or len(text.split()) < max(20, min(100, row.get("ocr_words", 0) // 10)):
            raise RuntimeError(f"validation failed for {row['record_id']}: pages={len(reader.pages)} words={len(text.split())}")
        embed_pdf_metadata(
            str(target),
            title=title,
            author="",
            publisher="",
            publication_date=(row.get("date") or row.get("langka_date") or "").replace("/", "-"),
            description=(
                f"Transkripsi OCR dari MPN/SIDAK. Sumber yang diizinkan: {row.get('page_url')}. "
                f"Rekaman Langka: {row.get('record_id')}. "
                "Gambar scan asli tidak diunduh karena jalur /arsip/storage/resize/ "
                "dilarang oleh robots.txt MPN. Lisensi halaman: CC BY-NC-SA 4.0."
            ),
            keywords="Gerwani; Gerwis; MPN; SIDAK; OCR; Indonesia; 1965",
        )
        # Re-read after metadata embedding and retain a compact auditable manifest.
        checked = PdfReader(str(target), strict=False)
        result = dict(
            record_id=row.get("record_id"),
            mpn_id=row.get("mpn_id"),
            title=title,
            source_page=row.get("page_url"),
            langka_source=row.get("langka_source_url"),
            license=row.get("license"),
            source_ocr_words=row.get("ocr_words"),
            pdf_pages=len(checked.pages),
            pdf_words=len("\n".join((p.extract_text() or "") for p in checked.pages).split()),
            file=str(target),
            bytes=target.stat().st_size,
            status="prepared",
        )
        output.append(result)
        if number % 10 == 0 or number == len(rows):
            print(f"{number}/{len(rows)} prepared", flush=True)
    with META.open("w", encoding="utf-8") as fh:
        for row in output:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"done {len(output)} PDFs; bytes={sum(x['bytes'] for x in output)}", flush=True)


if __name__ == "__main__":
    main()
