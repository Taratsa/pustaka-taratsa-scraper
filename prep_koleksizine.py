#!/usr/bin/env python3
"""Prepare koleksizine PDFs for upload: merge multipart, compress >90 MB,
embed metadata, write books_manifest.json."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "output" / "koleksizine"
FILES = OUT / "files"
READY = OUT / "ready"
sys.path.insert(0, str(HERE))
from pustaka.pdf import embed_pdf_metadata  # noqa: E402

MANIFEST = OUT / "manifest.json"
OUT_MANIFEST = OUT / "books_manifest.json"
LIMIT_MB = 90.0
LADDER = [150, 130, 110, 100, 90, 80, 72]

MERGES = {
    "buku-goblog": ("Buku Goblog", ["extracted/Goblog 1.pdf", "extracted/Goblog 2.pdf"]),
    "handbook-islamic-state-what-are-we-afraid-of": (
        "Handbook Islamic State: What Are We Afraid Of?",
        ["extracted/islamicstate1.PDF", "extracted/islamicstate2.PDF"]),
}
SKIP = {"forum-peranan-punk-dalam-masyarakat"}  # archive holds an MP3, not a document


def pages(p: Path) -> int:
    out = subprocess.run(["pdfinfo", str(p)], capture_output=True, text=True).stdout
    return int(out.split("Pages:")[1].split()[0])


def compress(src: Path, dst: Path) -> tuple[Path, dict]:
    mb = src.stat().st_size / 1e6
    if mb <= LIMIT_MB:
        return src, {"compressed": False}
    p0 = pages(src)
    for dpi in LADDER:
        tmp = dst.with_suffix(".tmp.pdf")
        cmd = ["gs", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=pdfwrite",
               "-dCompatibilityLevel=1.5", f"-sOutputFile={tmp}",
               "-dDetectDuplicateImages=true", "-dDownsampleColorImages=true",
               "-dColorImageDownsampleType=/Bicubic", f"-dColorImageResolution={dpi}",
               "-dColorImageDownsampleThreshold=1.0", "-dDownsampleGrayImages=true",
               "-dGrayImageDownsampleType=/Bicubic", f"-dGrayImageResolution={dpi}",
               "-dGrayImageDownsampleThreshold=1.0", "-dDownsampleMonoImages=true",
               f"-dMonoImageResolution={max(dpi * 2, 300)}",
               "-dAutoFilterColorImages=false", "-dColorImageFilter=/DCTEncode",
               "-dAutoFilterGrayImages=false", "-dGrayImageFilter=/DCTEncode", str(src)]
        subprocess.run(cmd, check=True, capture_output=True, timeout=1800)
        s = tmp.stat().st_size / 1e6
        if pages(tmp) == p0 and s < mb * 0.98 and s <= LIMIT_MB:
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp.replace(dst)
            return dst, {"compressed": True, "dpi": dpi, "src_mb": round(mb, 1),
                         "out_mb": round(s, 1)}
        tmp.unlink(missing_ok=True)
    return src, {"compressed": False, "over_limit": True, "mb": round(mb, 1)}


def merge(title: str, parts: list[Path], dst: Path) -> Path:
    from pypdf import PdfWriter
    w = PdfWriter()
    for p in parts:
        w.append(str(p))
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "wb") as fh:
        w.write(fh)
    return dst


def main() -> int:
    READY.mkdir(parents=True, exist_ok=True)
    rows = json.load(open(MANIFEST))
    by_slug = {r["slug"]: r for r in rows if r.get("status") == "ok"}
    out = []
    for slug, r in sorted(by_slug.items()):
        if slug in SKIP:
            continue
        src = Path(r["file"]) if r.get("file") else None
        if src and not src.is_absolute():
            src = OUT / src
        if slug in MERGES:
            title, parts = MERGES[slug]
            src = merge(title, [OUT / p for p in parts], READY / f"{slug}.pdf")
            r = {**r, "title": title}
        if not src or not src.exists():
            continue
        dst = READY / f"{slug}.pdf"
        if src != dst:
            src2, info = compress(src, dst)
            if src2 != src:
                src = src2
            elif src.resolve() != dst.resolve():
                shutil.copy(src, dst)
                src = dst
        else:
            info = {}
        year = re.search(r"(19|20)\d{2}", r.get("year") or "")
        date = f"{year.group(0)}-01-01" if year else r["date"]
        title = re.sub(r"\s+", " ", r["title"]).strip()
        author = re.split(r"\s+(?:Tahun|Zine|konten|Bahasa|DOWNLOAD)", (r.get("editor") or "").strip(), flags=re.I)[0].strip(" :;-,")
        note = (r.get("content_note") or "").strip()
        desc = f"Zine dari koleksizine.blogspot.com. Sumber: {r['post_url']}"
        if note:
            desc = f"{note}. " + desc
        embed_pdf_metadata(str(src), title=title, author=author, publisher="[s.n.]",
                           publication_date=date, subject="Zine; punk; DIY; budaya pinggiran",
                           keywords="zine; punk; DIY; koleksi zine",
                           description=desc[:900])
        out.append({
            "slug": slug, "title": title, "author": author, "date": date,
            "publisher": "[s.n.]", "language": r.get("language") or "Bahasa nusantara",
            "source": r["post_url"], "file": str(src),
            "bytes": src.stat().st_size, "pages": pages(src), **info,
        })
        print(f'{len(out):3} {src.stat().st_size/1e6:6.1f}MB {title[:60]}', flush=True)
    json.dump(out, open(OUT_MANIFEST, "w"), ensure_ascii=False, indent=1)
    print(f"ready {len(out)}; size {sum(r['bytes'] for r in out)/1e6:.0f} MB; "
          f"compressed {sum(1 for r in out if r.get('compressed'))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
