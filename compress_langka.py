#!/usr/bin/env python3
"""Compress embedded-source PDFs that exceed the upload limit (default 30 MB).

Ladder of image resolutions (dpi); the FIRST rung that gets <= limit wins (gentlest sufficient). A rung is rejected if
the output is not smaller than the input, or the page count changes. Originals are never touched: output goes to
output/langka_colonial/compressed/<source>/<name>. embed_langka.py prefers a compressed copy as the embed source."""
import json, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).parent / "output" / "langka_colonial"
LIMIT = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0
LADDER = [150, 130, 110, 100, 90, 80, 72]
LOG = ROOT / "compress_log.jsonl"


def pages(p):
    out = subprocess.run(["pdfinfo", str(p)], capture_output=True, text=True).stdout
    return int(out.split("Pages:")[1].split()[0])


def run(src, dst, dpi):
    cmd = ["gs", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.5", f"-sOutputFile={dst}",
           "-dDetectDuplicateImages=true", "-dDownsampleColorImages=true", "-dColorImageDownsampleType=/Bicubic",
           f"-dColorImageResolution={dpi}", "-dColorImageDownsampleThreshold=1.0", "-dDownsampleGrayImages=true",
           "-dGrayImageDownsampleType=/Bicubic", f"-dGrayImageResolution={dpi}", "-dGrayImageDownsampleThreshold=1.0",
           "-dDownsampleMonoImages=true", f"-dMonoImageResolution={max(dpi * 2, 300)}",
           "-dAutoFilterColorImages=false", "-dColorImageFilter=/DCTEncode", "-dAutoFilterGrayImages=false", "-dGrayImageFilter=/DCTEncode",
           str(src)]
    subprocess.run(cmd, check=True, capture_output=True, timeout=900)


def main():
    M = json.load(open(ROOT / "manifest.json"))
    done = set()
    if LOG.exists():
        done = {json.loads(l)["primary_id"] for l in open(LOG) if json.loads(l).get("status") == "compressed"}
    for m in M:
        n = Path(m["file"]).name
        src = ROOT / m["file"]
        mb = src.stat().st_size / 1e6
        if mb <= LIMIT or m["primary_id"] in done: continue
        dst = ROOT / "compressed" / m["source"] / (n if n.lower().endswith(".pdf") else n + ".pdf")
        dst.parent.mkdir(parents=True, exist_ok=True)
        p0 = pages(src); rec = {"primary_id": m["primary_id"], "src_mb": round(mb, 1), "tried": []}
        win = None
        for dpi in LADDER:
            tmp = dst.with_suffix(".tmp.pdf")
            try:
                t = time.time(); run(src, tmp, dpi); dt = time.time() - t
                s = tmp.stat().st_size / 1e6; ok_pages = pages(tmp) == p0
                rec["tried"].append({"dpi": dpi, "mb": round(s, 1), "pages_ok": ok_pages, "s": round(dt)})
                if ok_pages and s < mb * 0.98 and s <= LIMIT:
                    tmp.replace(dst); win = (dpi, s); break
            except Exception as e:
                rec["tried"].append({"dpi": dpi, "error": f"{type(e).__name__}"})
            finally:
                if tmp.exists(): tmp.unlink()
        if win:
            rec.update(status="compressed", dpi=win[0], out_mb=round(win[1], 1), pages=p0, out=str(dst.relative_to(ROOT)))
        else:
            rec.update(status="cannot_reach_limit", best=min((t.get("mb", 1e9) for t in rec["tried"]), default=None))
        open(LOG, "a").write(json.dumps(rec) + "\n")
        print(rec["primary_id"], rec["status"], f"{mb:.1f}->{rec.get('out_mb', rec.get('best'))}MB", rec.get("dpi", ""), flush=True)


main()
