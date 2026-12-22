#!/usr/bin/env python3
"""Measure OCR preservation across Ghostscript DPI rungs on representative scans."""
from __future__ import annotations
import json, re, subprocess, tempfile, shutil
from pathlib import Path
import requests
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output/wikisource_indeks_terbitan_berkala"
SCRATCH = Path.home() / ".hermes/cache/scratch/ocr_compress_pilot"
OCR_URL = "http://100.73.167.16:8020/ocr/raw"
DPIS = (200, 150, 120, 100, 90, 80, 72)
Q = 90


def tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def render(pdf: Path, page: int, work: Path) -> Path:
    stem = work / (pdf.stem + f"-p{page}")
    subprocess.run([
        "pdftoppm", "-f", str(page), "-l", str(page), "-scale-to", "1100",
        "-png", "-singlefile", str(pdf), str(stem)
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return Path(str(stem) + ".png")


def ocr(image: Path) -> str:
    r = requests.post(OCR_URL, data=image.read_bytes(),
                      headers={"Content-Type": "image/png"}, timeout=300)
    r.raise_for_status()
    return "\n".join(x.get("text", "") for x in r.json().get("results", []))


def compress(src: Path, dst: Path, dpi: int):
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
        f"-dJPEGQ={Q}", f"-sOutputFile={dst}", str(src),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def jaccard(a: str, b: str) -> float:
    x, y = tokens(a), tokens(b)
    if not x and not y:
        return 1.0
    if not x or not y:
        return 0.0
    return len(x & y) / len(x | y)


def main():
    latest = {}
    for line in (OUT / "prepare_manifest.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            if row.get("status") == "prepared":
                latest[row["index_title"]] = row
    wanted = [
        "Pembangun Kebedjikan Taon Ka 7 No. 83",
        "Majalah Horison 07/1969",
        "Majalah Annoer 16/1932",
        "Mingguan Djaja",
        "Aksi",
        "Addakhiil Bahasa Arab yang Berasal dari Bahasa Indonesia dalam Kitab Mu’jam Ad-Dakhiil Fii Al-Lughah Al-Arabiyyah Al-Hadiitsah wa Lahjaatihaa",
    ]
    rows = [next(x for x in latest.values() if x["title"] == title) for title in wanted]
    SCRATCH.mkdir(parents=True, exist_ok=True)
    result = []
    for row in rows:
        src = Path(row["prepared_path"])
        pages = len(PdfReader(str(src), strict=False).pages)
        probe_pages = sorted({max(1, pages // 5), max(1, pages // 2), max(1, pages - pages // 5)})
        baseline = {}
        with tempfile.TemporaryDirectory(dir=SCRATCH) as td:
            work = Path(td)
            for page in probe_pages:
                image = render(src, page, work)
                baseline[page] = ocr(image)
            for dpi in DPIS:
                candidate = work / f"candidate-{dpi}.pdf"
                compress(src, candidate, dpi)
                scores = []
                for page in probe_pages:
                    image = render(candidate, page, work)
                    text = ocr(image)
                    b = baseline[page]
                    scores.append({
                        "page": page,
                        "baseline_tokens": len(tokens(b)),
                        "candidate_tokens": len(tokens(text)),
                        "jaccard": round(jaccard(b, text), 4),
                        "baseline_chars": len(b),
                        "candidate_chars": len(text),
                    })
                result.append({
                    "title": row["title"], "source": str(src), "pages": pages,
                    "source_bytes": src.stat().st_size, "dpi": dpi,
                    "candidate_bytes": candidate.stat().st_size, "scores": scores,
                })
                print(json.dumps(result[-1], ensure_ascii=False), flush=True)
    (SCRATCH / "results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print("RESULT", SCRATCH / "results.json")


if __name__ == "__main__":
    main()
