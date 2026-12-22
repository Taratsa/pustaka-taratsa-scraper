#!/usr/bin/env python3
"""Embed complete ICW annual-report metadata into upload copies."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from urllib.parse import quote

import pypdf  # pyright: ignore[reportMissingImports]

from pustaka.pdf import embed_pdf_metadata

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "antikorupsi_laporan_akhir_tahun"
FILES = OUT / "files"
PREP = OUT / "prepared"

PUBLISHER = "Indonesia Corruption Watch (ICW)"
AUTHOR = "Indonesia Corruption Watch (ICW)"
LANGUAGE = "ind"
LICENSE = "CC BY-NC-SA 4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by-nc-sa/4.0/"


def archive_url(row: dict) -> str:
    a = row["archive"]
    return f"https://web.archive.org/web/{a['ts']}id_/{quote(a['url'], safe=':/%')}"


def main() -> int:
    source_rows = {r["report_year"]: r for r in json.load(open(OUT / "probe.json", encoding="utf-8"))}
    matches = {r["report_year"]: r for r in json.load(open(OUT / "archive_match.json", encoding="utf-8"))}
    download = {r["report_year"]: r for r in json.load(open(OUT / "download_manifest.json", encoding="utf-8"))} if (OUT / "download_manifest.json").exists() else {}
    PREP.mkdir(parents=True, exist_ok=True)
    manifest = []
    bad = []
    for year in sorted(source_rows, reverse=True):
        src = FILES / f"{year}_Laporan_Akhir_Tahun_ICW.pdf"
        try:
            reader = pypdf.PdfReader(str(src), strict=False)
            pages = len(reader.pages)
        except Exception as exc:  # noqa: BLE001
            bad.append({"year": year, "error": str(exc)[:180]})
            continue
        if pages <= 0:
            bad.append({"year": year, "error": "no readable pages"})
            continue
        s = source_rows[year]
        a = matches[year]
        dst = PREP / f"{year}_Laporan_Akhir_Tahun_ICW.pdf"
        shutil.copy2(src, dst)
        # Strip the publisher's own XMP packet first. Calibre-Web reads XMP
        # before the Info dict, so a leftover dc:creator from the designer
        # (2024 carried "Vickram Sombu") overrides the /Author we embed.
        import pikepdf  # pyright: ignore[reportMissingImports]
        tmpd = PREP / f".strip-{year}.pdf"
        with pikepdf.open(dst) as pdf:
            if "/Metadata" in pdf.Root:
                del pdf.Root.Metadata
            for page in pdf.pages:
                if "/Metadata" in page:
                    del page.Metadata
            pdf.save(tmpd, linearize=False)
        tmpd.replace(dst)
        source_url = s["source_url"]
        archived_file = archive_url(a)
        short = s.get("description", "")
        # Calibre-Web derives tags by splitting /Subject on commas. A source
        # page that repeats a sentence then yields the same tag twice and the
        # upload dies on UNIQUE(books_tags_link.book, tag) — 2018 did exactly
        # that. Drop repeated sentences before building the description.
        if short:
            seen, parts = set(), []
            for piece in re.split(r"(?<=[.!?])\s+", short):
                k = piece.strip().lower()
                if k and k not in seen:
                    seen.add(k)
                    parts.append(piece.strip())
            short = " ".join(parts)
        description = (
            f"{short} " if short else ""
        ) + (
            f"Laporan tahunan Indonesia Corruption Watch (ICW) untuk tahun {year}. "
            f"Sumber halaman: {source_url} "
            f"Salinan berkas diambil dari Internet Archive: {archived_file} "
            f"Atribusi: Indonesia Corruption Watch (ICW). "
            f"Lisensi sumber: {LICENSE} ({LICENSE_URL})."
        )
        # Calibre-Web's PDF importer uses /Subject as the visible description
        # (and may copy it into tags), so keep the attribution, source and
        # licence there rather than relying only on the XMP description.
        subject = description
        keywords = f"ICW, Indonesia Corruption Watch, laporan akhir tahun, antikorupsi, {year}"
        embed_pdf_metadata(
            str(dst),
            title=s["title"],
            author=AUTHOR,
            subject=subject,
            keywords=keywords,
            publisher=PUBLISHER,
            publication_date=f"{year}-01-01",
            description=description,
            write_xmp=True,
            backup=False,
        )
        fresh = pypdf.PdfReader(str(dst), strict=False)
        md = fresh.metadata or {}
        checks = {
            "title": md.get("/Title") == s["title"],
            "author": md.get("/Author") == AUTHOR,
            "publisher": md.get("/Publisher") == PUBLISHER,
            "date": md.get("/Date") == f"D:{year}0101",
            "pages": len(fresh.pages) == pages,
        }
        if not all(checks.values()):
            bad.append({"year": year, "error": f"metadata readback failed: {checks}"})
            continue
        manifest.append({
            "id": int(year),
            "year": year,
            "title": s["title"],
            "file": str(dst),
            "author": AUTHOR,
            "publisher": PUBLISHER,
            "language": LANGUAGE,
            "publication_date": f"{year}-01-01",
            "posted_at": s["posted_at"],
            "subtitle": s.get("subtitle", ""),
            "description": description,
            "subject": subject,
            "keywords": keywords,
            "rights": LICENSE,
            "rights_url": LICENSE_URL,
            "source_url": source_url,
            "source_file_url": s["file_url"],
            "archive_url": archived_file,
            "pages": pages,
            "bytes": dst.stat().st_size,
            "content_basis": "original PDF recovered from Wayback because live dokumen path returns 404",
        })
    json.dump(manifest, open(OUT / "books_manifest.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump({"bad": bad, "count": len(manifest)}, open(OUT / "prepare_audit.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"prepared": len(manifest), "bad": bad}, ensure_ascii=False))
    return 0 if not bad else 2


if __name__ == "__main__":
    raise SystemExit(main())
