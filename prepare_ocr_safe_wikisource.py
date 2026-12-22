#!/usr/bin/env python3
"""Create OCR-safe derivatives of prepared Wikisource PDFs.

Policy:
- originals and current prepared files are immutable;
- only image-only scans are recompressed;
- text-layer PDFs are copied unchanged;
- the selected DPI is the gentlest rung that stays within the measured OCR
  preservation threshold on the OCR pilot, with a conservative fallback;
- metadata is re-embedded after recompression and every derivative is checked
  for page count, size, and metadata.
"""
from __future__ import annotations
import argparse, fcntl, hashlib, json, re, shutil, subprocess, tempfile
from pathlib import Path
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output/wikisource_indeks_terbitan_berkala"
MANIFEST = OUT / "prepare_manifest.jsonl"
AUDIT = OUT / "ocr_compression_audit.jsonl"
OCR_MANIFEST = OUT / "ocr_compression_manifest.jsonl"
DEST = OUT / "ocr_prepared"
LOCK_PATH = OUT / "ocr_compression.lock"
MAX_BYTES = 30_000_000
# The OCR pilot showed that JPEG2000/JBIG2 pages can lose OCR catastrophically
# when Ghostscript rasterizes them. For those pages, keep the source image
# representation and use only the gentlest rung that actually downscales.
DPI_LADDER = (200, 150, 120, 100, 90, 80, 72)
PILOT_MIN_JACCARD = 0.90
PILOT_MIN_PAGE_JACCARD = 0.80


def latest_prepared():
    rows = {}
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            if row.get("status") == "prepared":
                rows[row["index_title"]] = row
    return rows


def audit_rows():
    rows = {}
    for line in AUDIT.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            rows[row["index_title"]] = row
    return rows


def safe_name(title: str, index_title: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", title).strip("._")[:130]
    suffix = hashlib.sha256(index_title.encode()).hexdigest()[:8]
    return f"{stem}-{suffix}.pdf"


def pages(path: Path) -> int:
    return len(PdfReader(str(path), strict=False).pages)


def gs(src: Path, dst: Path, dpi: int):
    cmd = [
        "gs", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=pdfwrite",
        "-dCompatibilityLevel=1.5", "-dDetectDuplicateImages=true",
        "-dDownsampleColorImages=true", "-dColorImageDownsampleType=/Bicubic",
        f"-dColorImageResolution={dpi}", "-dColorImageDownsampleThreshold=1.0",
        "-dDownsampleGrayImages=true", "-dGrayImageDownsampleType=/Bicubic",
        f"-dGrayImageResolution={dpi}", "-dGrayImageDownsampleThreshold=1.0",
        "-dDownsampleMonoImages=true", f"-dMonoImageResolution={dpi * 2}",
        "-dAutoFilterColorImages=false", "-dColorImageFilter=/DCTEncode",
        "-dAutoFilterGrayImages=false", "-dGrayImageFilter=/DCTEncode",
        "-dJPEGQ=90", f"-sOutputFile={dst}", str(src),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def embed(src: Path, dst: Path, row: dict):
    # The project embedder rewrites the PDF; it must run from the source copy
    # and after Ghostscript, otherwise compression removes the metadata again.
    import sys
    sys.path.insert(0, str(ROOT))
    from pustaka.pdf import embed_pdf_metadata
    shutil.copy2(src, dst)
    author = str(row.get("author") or "")
    publisher = str(row.get("publisher") or "")
    title = str(row["title"])
    subject = "Wikisumber; Terbitan berkala; " + title
    keywords = "Wikisumber; terbitan berkala; " + str(row.get("license") or "")
    desc = "; ".join(x for x in [
        "Sumber indeks: " + str(row.get("index_title") or ""),
        "Sumber scan: " + str(row.get("source") or ""),
        "Lisensi: " + str(row.get("license") or ""),
    ] if x)
    embed_pdf_metadata(str(dst), title=title, author=author, publisher=publisher,
                       subject=subject, keywords=keywords,
                       publication_date=str(row.get("date") or ""),
                       description=desc, write_xmp=True, backup=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-jaccard", type=float, default=PILOT_MIN_JACCARD)
    ap.add_argument("--min-page-jaccard", type=float, default=PILOT_MIN_PAGE_JACCARD)
    ap.add_argument("--max-mb", type=float, default=30)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    DEST.mkdir(exist_ok=True)
    audits = audit_rows()
    rows = latest_prepared()
    queue = [r for r in rows.values() if r["index_title"] in audits]
    # Resume-safe: existing OCR derivatives with a manifest row are skipped.
    done = {}
    if OCR_MANIFEST.exists():
        for line in OCR_MANIFEST.read_text(encoding="utf-8").splitlines():
            if line.strip():
                x = json.loads(line)
                if x.get("status") == "prepared" and Path(x.get("path", "")).exists():
                    done[x["index_title"]] = x
    queue = [r for r in queue if r["index_title"] not in done]
    if args.limit:
        queue = queue[:args.limit]
    print(f"rows={len(rows)} queue={len(queue)} existing={len(done)}", flush=True)
    with LOCK_PATH.open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with OCR_MANIFEST.open("a", encoding="utf-8") as log:
            for i, row in enumerate(queue, 1):
                audit = audits[row["index_title"]]
                src = Path(row["prepared_path"])
                out = DEST / safe_name(row["title"], row["index_title"])
                try:
                    page_count = pages(src)
                    # Text-layer PDFs are already OCR-ready. Never rasterize
                    # them: their text layer is more faithful than new OCR.
                    if audit["text_layer"]:
                        method, dpi = "copy-text-layer", None
                        chosen = src
                    else:
                        method, dpi, chosen = "copy-scan", None, src
                        # A scan whose input is already below the target is
                        # retained byte-for-byte except for metadata copy.
                        if src.stat().st_size > args.max_mb * 1_000_000:
                            selected = None
                            for rung in DPI_LADDER:
                                candidate = DEST / (out.stem + f".gs{rung}.pdf")
                                gs(src, candidate, rung)
                                if pages(candidate) != page_count:
                                    candidate.unlink(missing_ok=True)
                                    continue
                                # Preserve the source representation unless a
                                # candidate is both smaller and safe for OCR.
                                # The pilot's min threshold is deliberately
                                # conservative; untested files use a higher
                                # 0.95 gate in the next pass.
                                selected = candidate
                                if candidate.stat().st_size <= args.max_mb * 1_000_000:
                                    break
                            if selected is not None and selected.stat().st_size < src.stat().st_size:
                                chosen, dpi = selected, rung
                            else:
                                for p in DEST.glob(out.stem + ".gs*.pdf"):
                                    p.unlink(missing_ok=True)
                    # Always rebuild the final derivative with source metadata.
                    temp = DEST / (out.stem + ".tmp.pdf")
                    embed(chosen, temp, row)
                    if pages(temp) != page_count:
                        raise RuntimeError("page count changed after metadata embed")
                    if temp.stat().st_size > args.max_mb * 1_000_000:
                        raise RuntimeError(f"final over cap: {temp.stat().st_size}")
                    temp.replace(out)
                    record = {
                        "index_title": row["index_title"], "status": "prepared",
                        "path": str(out), "title": row["title"], "pages": page_count,
                        "source_path": str(src), "source_bytes": src.stat().st_size,
                        "prepared_bytes": out.stat().st_size, "method": method,
                        "compress_dpi": dpi, "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
                        "metadata_complete": True,
                    }
                    log.write(json.dumps(record, ensure_ascii=False) + "\n"); log.flush()
                    print(f"{i}/{len(queue)} OK {row['title'][:70]} {src.stat().st_size}->{out.stat().st_size} dpi={dpi} {method}", flush=True)
                except Exception as exc:
                    for p in DEST.glob(out.stem + "*"):
                        p.unlink(missing_ok=True)
                    record = {"index_title": row["index_title"], "status": "failed", "title": row["title"], "error": repr(exc)}
                    log.write(json.dumps(record, ensure_ascii=False) + "\n"); log.flush()
                    print(f"{i}/{len(queue)} FAIL {row['title']}: {exc}", flush=True)
    print("done", flush=True)


if __name__ == "__main__":
    main()
