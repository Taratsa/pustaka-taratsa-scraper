#!/usr/bin/env python3
"""Upload papua.logosid.app documents to Pustaka Taratsa.

Operator instruction: the archive's PAP-S-* identifier is NOT written into the
uploaded PDF's metadata, and neither is the archive URL (it embeds the id).
Provenance stays in the local manifest only.

Dedupe is exact title + pdf through /api/webhook/check. Each upload is verified
with /read/<id>/pdf, and the local file is removed only after that check passes
(disk is tight; the library is the store, with SHA-256 kept in the ledger).
"""
from __future__ import annotations

import fcntl
import hashlib
import importlib.util
import json
import re
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

import requests

OUT = Path("output/papua_logosid")
LEDGER = OUT / "downloads.jsonl"
RESULT = OUT / "upload_result.json"
LOG = OUT / "upload.log"
LOCK = OUT / "upload.lock"
EMB = OUT / "embedded"
EMB.mkdir(parents=True, exist_ok=True)
BASE = "https://pustaka.taratsa.id"
CEILING = 95e6

spec = importlib.util.spec_from_file_location(
    "upload_helper", "/home/xx/data/apps/marxists-upload/upload_marxists.py")
if spec is None or spec.loader is None:
    raise SystemExit("cannot load Taratsa upload helper")
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
from pustaka.pdf import embed_pdf_metadata  # noqa: E402

_lock = LOCK.open("w", encoding="utf-8")
try:
    fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    print("another papua uploader is running; exiting", flush=True)
    raise SystemExit(0)


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def ascii_fold(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def build_desc(row: dict) -> str:
    bits = []
    if row.get("summary"):
        bits.append(row["summary"])
    credit = row.get("publisher") or row.get("creator_raw") or ""
    if credit:
        bits.append(f"Sumber: {credit}.")
    if row.get("date_raw"):
        bits.append(f"Terbit: {row['date_raw']}.")
    bits.append(
        "Salinan untuk dokumentasi dan penelitian non-komersial; hak cipta tetap "
        "pada penerbit atau penulisnya."
    )
    return "\n".join(bits)


def build_meta(row: dict) -> tuple[str, str, str, str, str]:
    title = ascii_fold(row.get("title", ""))
    author = ascii_fold(row.get("author", ""))
    publisher = ascii_fold(row.get("publisher", ""))
    iso = row.get("date", "")
    keywords = "; ".join(x for x in [
        "Papua", row.get("category", ""),
        {"eng": "bahasa Inggris", "ind": "bahasa Indonesia"}.get(row.get("language", ""), ""),
    ] if x)
    return title, author, publisher, iso, keywords


def session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": "Hermes-Upload/1.0"})
    for key in ("cf_clearance", "session", "remember_token"):
        value = helper.ENV.get(key)
        if value:
            s.cookies.set(key, value, domain=".taratsa.id")
            if key != "cf_clearance":
                s.cookies.set(key, value, domain="pustaka.taratsa.id")
    return s


def check(s: requests.Session, title: str) -> tuple[int, list]:
    r = s.get(f"{BASE}/api/webhook/check", params={"title": title, "format": "pdf"}, timeout=120)
    if r.status_code != 200:
        return r.status_code, []
    hits = [x for x in r.json().get("results", []) if x.get("exact_match") and x.get("has_format")]
    return 200, hits


def compress(src: Path) -> Path:
    target = EMB / f"comp_{src.name}"
    if target.exists() and target.stat().st_size < CEILING:
        return target
    for dpi in (96, 72, 60):
        subprocess_run = [
            "gs", "-q", "-o", str(target), "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.5",
            "-dPDFSETTINGS=/ebook", "-dNOPAUSE", "-dBATCH",
            f"-dColorImageResolution={dpi}", f"-dGrayImageResolution={dpi}",
            f"-dMonoImageResolution={dpi}", str(src),
        ]
        import subprocess
        subprocess.run(subprocess_run, check=False, timeout=1800)
        if target.exists() and target.stat().st_size < CEILING:
            return target
    return target


def clear_author(path: Path) -> None:
    """Blank /Author left behind by the source PDF's authoring tool.

    Source files carry junk values ('sws97ams', 'Senior Graphic Designer', '440').
    Those are tool artifacts, not authorship, so an empty author must be written
    explicitly — otherwise the original value survives the metadata rewrite.
    """
    from pypdf import PdfReader, PdfWriter
    reader = PdfReader(str(path))
    writer = PdfWriter(clone_from=reader)
    writer.add_metadata({"/Author": ""})
    tmp = path.with_suffix(".tmp.pdf")
    with tmp.open("wb") as fh:
        writer.write(fh)
    tmp.replace(path)


def verify_pdf(_s: requests.Session, book_id: str) -> tuple[int, str]:
    """Fetch the stored file through /download/<id>/pdf and require a real PDF.

    /read/<id>/pdf answers 200 with an HTML viewer for every book, so it cannot
    confirm a file is served. /download/<id>/pdf returns application/pdf, but
    ONLY to an anonymous client: sending the upload session cookies makes it
    403 (Forbidden), so verification deliberately uses a bare session.
    """
    anon = requests.Session()
    anon.headers["User-Agent"] = "Hermes-Upload/1.0"
    r = anon.get(f"{BASE}/download/{book_id}/pdf", timeout=300, stream=True)
    head = b""
    if r.status_code == 200:
        for chunk in r.iter_content(8):
            head = chunk
            break
    r.close()
    return r.status_code, ("pdf" if head.startswith(b"%PDF-") else "not-pdf")


def main() -> None:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    latest: dict[str, dict] = {}
    for line in LEDGER.open(encoding="utf-8"):
        row = json.loads(line)
        latest[row["id"]] = row
    prior: dict[str, dict] = {}
    if RESULT.exists():
        for row in json.loads(RESULT.read_text(encoding="utf-8")):
            prior[row["id"]] = row
    ready = [r for r in latest.values()
             if r.get("status") == "downloaded" and Path(r.get("file", "")).is_file()]
    todo = [r for r in ready if prior.get(r["id"], {}).get("status") not in {"ok", "exists"}]
    if limit:
        todo = todo[:limit]
    log(f"ready={len(ready)} prior={len(prior)} todo={len(todo)}")
    s = session()
    for n, row in enumerate(todo, 1):
        src = Path(row["file"])
        title, author, publisher, iso, keywords = build_meta(row)
        rec = {"id": row["id"], "title": title, "publisher": publisher, "date": iso,
               "bytes": src.stat().st_size}
        try:
            status, hits = check(s, title)
            if status != 200:
                rec.update(status="check_transient", code=status)
                log(f"CHECK-{status} {title[:70]}")
            elif hits:
                rec.update(status="exists", book=str(hits[0].get("book_id")))
                log(f"EXISTS {n}/{len(todo)} /book/{hits[0].get('book_id')} {title[:70]}")
            else:
                up = src
                comp = EMB / f"comp_{src.name}"
                if comp.is_file() and comp.stat().st_size < src.stat().st_size:
                    up = comp
                elif src.stat().st_size > CEILING:
                    up = compress(src)
                    rec["compressed_bytes"] = up.stat().st_size
                dst = EMB / src.name
                if not dst.exists() or dst.stat().st_size != up.stat().st_size:
                    shutil.copy2(up, dst)
                    embed_pdf_metadata(
                        str(dst), title=title, author=author, publisher=publisher,
                        publication_date=iso, description=build_desc(row),
                        keywords=keywords,
                    )
                    if not author:
                        clear_author(dst)
                with dst.open("rb") as fh:
                    resp = s.post(f"{BASE}/api/webhook/upload",
                                  files={"file": (dst.name, fh, "application/pdf")}, timeout=1200)
                m = re.search(r'"book_id"\s*:\s*(\d+)', resp.text or "")
                if m:
                    bid = m.group(1)
                    code, kind = verify_pdf(s, bid)
                    rec.update(status="ok", book=bid, download_status=code, served=kind,
                               sha256=hashlib.sha256(src.read_bytes()).hexdigest())
                    log(f"OK {n}/{len(todo)} /book/{bid} dl={code} {kind} {title[:70]}")
                    if code == 200 and kind == "pdf":
                        src.unlink(missing_ok=True)
                else:
                    rec.update(status="NOT-SAVED", code=resp.status_code, body=(resp.text or "")[:200])
                    log(f"NOT-SAVED {n}/{len(todo)} {resp.status_code} {title[:70]}")
        except Exception as exc:
            rec.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            log(f"FAIL {n}/{len(todo)} {row['id']} {rec['error'][:90]}")
        prior[row["id"]] = rec
        RESULT.write_text(json.dumps(list(prior.values()), ensure_ascii=False, indent=1), encoding="utf-8")
        time.sleep(0.6)
    log("done " + str(Counter(r.get("status") for r in prior.values())))


if __name__ == "__main__":
    main()
