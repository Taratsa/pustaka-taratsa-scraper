#!/usr/bin/env python3
"""Benchmark native-resolution image-stream recompression against TurboOCR."""
from __future__ import annotations
import io, json, re, statistics, subprocess, tempfile
from pathlib import Path
import pikepdf
import requests
from PIL import Image
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output/wikisource_indeks_terbitan_berkala"
SCRATCH = Path.home() / ".hermes/cache/scratch/ocr_direct_recompress"
OCR_URL = "http://100.73.167.16:8020/ocr/raw"
QUALITIES = (95, 90, 85, 80, 75, 70, 65)


def tokens(text):
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def jaccard(a, b):
    x, y = tokens(a), tokens(b)
    if not x and not y:
        return 1.0
    if not x or not y:
        return 0.0
    return len(x & y) / len(x | y)


def render(pdf, page, work):
    stem = work / (pdf.stem + f"-p{page}")
    subprocess.run([
        "pdftoppm", "-f", str(page), "-l", str(page), "-scale-to", "1100",
        "-png", "-singlefile", str(pdf), str(stem)
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return Path(str(stem) + ".png")


def ocr(image):
    response = requests.post(
        OCR_URL, data=image.read_bytes(),
        headers={"Content-Type": "image/png"}, timeout=300,
    )
    response.raise_for_status()
    return "\n".join(x.get("text", "") for x in response.json().get("results", []))


def recompress(src, dst, quality):
    changed = 0
    skipped = []
    with pikepdf.open(src) as pdf:
        seen = set()
        for page in pdf.pages:
            for name, obj in list(page.Resources.get("/XObject", {}).items()):
                if obj.get("/Subtype") != pikepdf.Name("/Image"):
                    continue
                key = obj.objgen
                if key in seen:
                    continue
                seen.add(key)
                filt = str(obj.get("/Filter", ""))
                if obj.get("/ImageMask") is True or "/SMask" in obj or any(
                    f in filt for f in ("JPXDecode", "JBIG2Decode", "CCITTFaxDecode")
                ):
                    skipped.append({"name": str(name), "filter": filt})
                    continue
                try:
                    pil = pikepdf.PdfImage(obj).as_pil_image(
                        apply_decode_array=True, apply_mask=False
                    )
                    if pil.mode in ("1", "L", "P"):
                        pil = pil.convert("L")
                        colorspace = pikepdf.Name("/DeviceGray")
                    else:
                        pil = pil.convert("RGB")
                        colorspace = pikepdf.Name("/DeviceRGB")
                    buf = io.BytesIO()
                    # 4:2:0 is deliberately avoided: tiny glyph strokes are
                    # exactly what OCR needs, and native resolution is retained.
                    pil.save(buf, format="JPEG", quality=quality,
                             optimize=True, progressive=False, subsampling=0)
                    obj.write(buf.getvalue(), filter=pikepdf.Name("/DCTDecode"))
                    obj["/Width"] = pil.width
                    obj["/Height"] = pil.height
                    obj["/ColorSpace"] = colorspace
                    obj["/BitsPerComponent"] = 8
                    for key2 in ("/DecodeParms", "/ImageMask"):
                        if key2 in obj:
                            del obj[key2]
                    changed += 1
                except Exception as exc:
                    skipped.append({"name": str(name), "filter": filt,
                                    "reason": f"{type(exc).__name__}:{exc}"})
        pdf.save(dst)
    return {"changed": changed, "skipped": skipped}


def main():
    latest = {}
    for line in (OUT / "prepare_manifest.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            if row.get("status") == "prepared":
                latest[row["index_title"]] = row
    wanted = [
        "Pembangun Kebedjikan Taon Ka 7 No. 83",
        "Mingguan Djaja",
        "Majalah Annoer 16/1932",
        "Aksi",
        "Majalah Berita Kota Gedang 06-07/1933",
        "Pantja Warna 15 Januari 1957",
        "Majalah Horison 07/1969",
    ]
    rows = [next(x for x in latest.values() if x["title"] == title) for title in wanted]
    SCRATCH.mkdir(parents=True, exist_ok=True)
    results = []
    for row in rows:
        source = Path(row["prepared_path"])
        page_count = len(PdfReader(str(source), strict=False).pages)
        probe_pages = sorted({max(1, page_count // 5), max(1, page_count // 2),
                              max(1, page_count - page_count // 5)})
        with tempfile.TemporaryDirectory(dir=SCRATCH) as td0:
            work = Path(td0)
            baseline = {p: ocr(render(source, p, work)) for p in probe_pages}
            for quality in QUALITIES:
                candidate = work / f"candidate-q{quality}.pdf"
                details = recompress(source, candidate, quality)
                scores = []
                for page in probe_pages:
                    got = ocr(render(candidate, page, work))
                    scores.append({
                        "page": page,
                        "jaccard": round(jaccard(baseline[page], got), 4),
                        "baseline_tokens": len(tokens(baseline[page])),
                        "candidate_tokens": len(tokens(got)),
                    })
                result = {
                    "title": row["title"], "source": str(source),
                    "source_bytes": source.stat().st_size, "quality": quality,
                    "candidate_bytes": candidate.stat().st_size,
                    "changed": details["changed"], "skipped": details["skipped"],
                    "scores": scores,
                    "min_jaccard": min(x["jaccard"] for x in scores),
                    "avg_jaccard": round(statistics.mean(x["jaccard"] for x in scores), 4),
                }
                results.append(result)
                print(json.dumps(result, ensure_ascii=False), flush=True)
    output = SCRATCH / "results.json"
    output.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print("RESULT", output)


if __name__ == "__main__":
    main()
