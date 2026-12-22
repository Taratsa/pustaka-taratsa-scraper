#!/usr/bin/env python3
"""Embed complete catalogue metadata into Kaoem Telapak PDFs.

Input   output/kaoemtelapak_publications/manifest.jsonl
Output  output/kaoemtelapak_publications/prepared/<source_id>.pdf
        output/kaoemtelapak_publications/prepare_manifest.jsonl

Every prepared file keeps its original page count and is re-opened after
saving to prove it parses. Files over the 30,000,000-byte upload cap are
compressed with Ghostscript and re-embedded.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pikepdf

OUT = Path(__file__).resolve().parent / "output" / "kaoemtelapak_publications"
PREPARED = OUT / "prepared"
MAX_BYTES = 30_000_000


def clean(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def embed(src: Path, dst: Path, row: dict[str, Any]) -> None:
    with pikepdf.open(src) as pdf:
        pages = len(pdf.pages)
        with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
            meta["dc:title"] = row["upload_title"]
            meta["dc:creator"] = [row["author"]]
            meta["dc:description"] = clean(row["description"])[:4000]
            meta["dc:publisher"] = [row["publisher"]]
            if row.get("date"):
                meta["dc:date"] = row["date"]
            meta["dc:language"] = [row["language"]]
            meta["dc:rights"] = [row["rights"]]
            meta["pdf:Keywords"] = row.get("keywords", "")
            meta["xmp:CreatorTool"] = row["publisher"]
        pdf.docinfo["/Title"] = row["upload_title"]
        pdf.docinfo["/Author"] = row["author"]
        pdf.docinfo["/Subject"] = clean(row["description"])[:1500]
        pdf.docinfo["/Keywords"] = row.get("keywords", "")
        pdf.docinfo["/Creator"] = row["publisher"]
        if row.get("date"):
            pdf.docinfo["/CreationDate"] = "D:" + row["date"].replace("-", "") + "000000+07'00'"
        try:
            pdf.Root["/Lang"] = pikepdf.String(row["language"])
        except Exception:  # noqa: BLE001
            pass
        pdf.save(dst, linearize=False)
    with pikepdf.open(dst) as check:
        if len(check.pages) != pages:
            raise RuntimeError(f"page count changed {pages} -> {len(check.pages)}")


def compress(src: Path, dst: Path) -> None:
    subprocess.run(
        ["/usr/sbin/gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=pdfwrite",
         "-dCompatibilityLevel=1.4", "-dPDFSETTINGS=/ebook", "-dDetectDuplicateImages=true",
         f"-sOutputFile={dst}", str(src)],
        check=True,
    )


def main() -> int:
    PREPARED.mkdir(parents=True, exist_ok=True)
    rows = [json.loads(x) for x in (OUT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    ledger = OUT / "prepare_manifest.jsonl"
    done = {}
    if ledger.exists():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                if r.get("status") == "prepared":
                    done[r["source_id"]] = r
    out = ledger.open("a", encoding="utf-8")
    for i, row in enumerate(rows, 1):
        sid = row["source_id"]
        if sid in done:
            continue
        src = Path(row.get("local_path") or "")
        if not src.exists():
            rec = {"source_id": sid, "status": "missing_source"}
            out.write(json.dumps(rec, ensure_ascii=False) + "\n"); out.flush()
            continue
        dst = PREPARED / f"{sid}.pdf"
        try:
            tmp = dst.with_suffix(".tmp.pdf")
            embed(src, tmp, row)
            if tmp.stat().st_size > MAX_BYTES:
                gs_out = dst.with_suffix(".gs.pdf")
                compress(tmp, gs_out)
                if gs_out.stat().st_size <= MAX_BYTES:
                    gs_out.replace(tmp)
                else:
                    gs_out.unlink(missing_ok=True)
            tmp.replace(dst)
            with pikepdf.open(dst) as pdf:
                pages = len(pdf.pages)
            rec = {"source_id": sid, "status": "prepared", "path": str(dst),
                   "source_bytes": src.stat().st_size, "prepared_bytes": dst.stat().st_size,
                   "pages": pages, "compressed": dst.stat().st_size != src.stat().st_size and row.get("bytes") != dst.stat().st_size}
        except Exception as exc:  # noqa: BLE001
            rec = {"source_id": sid, "status": "failed", "error": repr(exc)}
        out.write(json.dumps(rec, ensure_ascii=False) + "\n"); out.flush()
        print(f"prepare {i}/{len(rows)} {sid} {rec['status']} {rec.get('prepared_bytes','')}", flush=True)
    out.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
