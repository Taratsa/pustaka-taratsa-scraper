#!/usr/bin/env python3
"""Build one-page facsimile PDFs for Delpher ANP radio bulletins.

The ANP collection has no issue PDF: Delpher serves the typescript as an OCR
text object plus a page JPEG. This script fetches both from the permitted
resource endpoints, renders image + transcription to a single-page PDF, embeds
catalogue metadata, and uploads after an exact-title/PDF check.
"""
from __future__ import annotations

import fcntl
import hashlib
import html
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from urllib.parse import quote

import requests
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from pustaka.pdf import embed_pdf_metadata  # noqa: E402

OUT = ROOT / "output" / "langka_gerwani"
QUEUE = OUT / "delpher_issue_queue.jsonl"
DOWNLOADS = OUT / "delpher_issue_downloads.jsonl"
RESULT = OUT / "anp_upload_result.json"
LOG = OUT / "anp_upload.log"
LOCK = OUT / "anp_upload.lock"
WORK = OUT / "anp_pdfs"
WORK.mkdir(exist_ok=True)

BASE = "https://pustaka.taratsa.id"
UA_ARCH = (
    "PustakaTaratsa-Archiver/1.0 "
    "(https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
)
UA_UP = "Hermes-Upload/1.0"

spec = importlib.util.spec_from_file_location("upload_helper", "/home/xx/data/apps/marxists-upload/upload_marxists.py")
if spec is None or spec.loader is None:
    raise RuntimeError("cannot load Taratsa upload helper")
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)

_lock = LOCK.open("w", encoding="utf-8")
try:
    fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    print("another ANP uploader is running; exiting", flush=True)
    raise SystemExit(0)


def log(message: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def clean(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip(" .,;:")


def render(issue: str, ocr: str, jpeg: bytes, target: Path) -> None:
    data_uri = "data:image/jpeg;base64," + __import__("base64").b64encode(jpeg).decode()
    title = issue
    doc = f"""<!doctype html><html lang="id"><head><meta charset="utf-8"><style>
@page {{ size: A4; margin: 12mm; }}
body {{ font-family: 'DejaVu Sans', sans-serif; font-size: 9pt; color:#111; }}
h1 {{ font-size: 11pt; margin: 0 0 6pt; }}
img {{ max-width: 100%; max-height: 42vh; object-fit: contain; display:block; margin: 0 auto 8pt; }}
pre {{ white-space: pre-wrap; font-size: 8.5pt; line-height: 1.3; border-top: 1px solid #999; padding-top: 6pt; }}
</style></head><body>
<h1>ANP Nieuwsbericht — {html.escape(title)}</h1>
<img src="{data_uri}" alt="scan">
<pre>{html.escape(ocr)}</pre>
</body></html>"""
    with tempfile.TemporaryDirectory(prefix="anp-") as tmp:
        src = Path(tmp) / "p.html"
        src.write_text(doc, encoding="utf-8")
        subprocess.run(
            ["/usr/bin/chromium", "--headless", "--no-sandbox", "--disable-gpu",
             "--disable-dev-shm-usage", "--no-pdf-header-footer",
             f"--print-to-pdf={target}", src.as_uri()],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=180,
        )


def main() -> None:
    queue = {row["issue"]: row for row in (json.loads(l) for l in QUEUE.open(encoding="utf-8"))}
    done_status = {row["issue"]: row for row in (json.loads(l) for l in DOWNLOADS.open(encoding="utf-8"))}
    targets = [i for i, r in done_status.items() if r.get("status") == "not_found" and i.startswith("anp:")]
    prior = {}
    if RESULT.exists():
        prior = {r["issue"]: r for r in json.loads(RESULT.read_text(encoding="utf-8"))}
    session = requests.Session()
    session.headers.update({"User-Agent": UA_ARCH})
    up = requests.Session()
    up.headers.update({"User-Agent": UA_UP})
    for key in ("cf_clearance", "session", "remember_token"):
        value = helper.ENV.get(key)
        if value:
            up.cookies.set(key, value, domain=".taratsa.id")
            if key != "cf_clearance":
                up.cookies.set(key, value, domain="pustaka.taratsa.id")
    log(f"anp targets={len(targets)} prior={len(prior)}")
    for n, issue in enumerate(targets, 1):
        if prior.get(issue, {}).get("status") in ("ok", "exists"):
            continue
        row = queue.get(issue, {})
        # ANP bulletins are numbered within a day; three can share one date, so the
        # bulletin number disambiguates the title (dedupe is title+format).
        number = issue.split(":")[4] if issue.count(":") >= 4 else ""
        publication = clean(row.get("publication")) or "ANP Radiobulletin"
        date = (row.get("dates") or [""])[0][:10]
        title = f"{publication}, {date}" + (f" (no. {number})" if number else "")
        rec = {"issue": issue, "title": title, "langka_ids": row.get("langka_ids")}
        try:
            ocr_resp = session.get(
                f"https://www.delpher.nl/nl/api/resource?identifier={issue}&coll=anp&operation=download&type=objectocr",
                timeout=120)
            image_id = quote(f"http://resolver.kb.nl/resolve?urn={issue}:image", safe="")
            img_resp = session.get(
                f"https://www.delpher.nl/nl/api/downloadimage?id={image_id}&useresolver=false&zoom=0.27&w=2048",
                timeout=180)
            if ocr_resp.status_code != 200 or img_resp.status_code != 200:
                raise RuntimeError(f"HTTP ocr={ocr_resp.status_code} img={img_resp.status_code}")
            target = WORK / (re.sub(r"[^A-Za-z0-9._-]+", "_", issue) + ".pdf")
            render(issue, ocr_resp.text, img_resp.content, target)
            pages = len(PdfReader(str(target), strict=False).pages)
            desc = (
                f"Sumber digital: https://www.delpher.nl/nl/radiobulletins/view?coll=anp&identifier={issue}\n"
                f"Delpher/KB URN: {issue}\nRekaman katalog Langka: {', '.join(row.get('langka_ids') or [])}\n"
                "Berisi gambar halaman (JPEG 2048 px) dan transkripsi OCR dari Delpher.\n"
                "Digunakan dengan dasar penggunaan wajar (fair use) untuk arsip nirlaba; "
                "hak cipta milik penerbit/penulis asli. Digitalisasi: Koninklijke Bibliotheek (KB)."
            )
            embed_pdf_metadata(str(target), title=title, author="", publisher="ANP",
                               publication_date=(row.get("dates") or [""])[0][:10],
                               description=desc, keywords="ANP; radiobulletin; Indonesia; Delpher; KB")
            q = up.get(BASE + "/api/webhook/check", params={"title": title, "format": "pdf"}, timeout=90)
            matches = [x for x in q.json().get("results", []) if x.get("exact_match") and x.get("has_format")] if q.status_code == 200 else None
            if matches is None:
                rec.update(status="check_transient", code=q.status_code)
            elif matches:
                rec.update(status="exists", book=str(matches[0].get("book_id")))
            else:
                with target.open("rb") as fh:
                    r = up.post(BASE + "/api/webhook/upload",
                                files={"file": (target.name, fh, "application/pdf")}, timeout=900)
                m = re.search(r'"book_id"\s*:\s*(\d+)', r.text or "")
                if m:
                    rd = up.get(f"{BASE}/read/{m.group(1)}/pdf", timeout=90, stream=True)
                    rd.close()
                    rec.update(status="ok", book=m.group(1), read_status=rd.status_code,
                               bytes=target.stat().st_size, pages=pages,
                               sha256=hashlib.sha256(target.read_bytes()).hexdigest())
                else:
                    rec.update(status="NOT-SAVED", code=r.status_code, body=(r.text or "")[:200])
            log(f"{n}/{len(targets)} {rec['status']:10s} {issue} {rec.get('book','')}")
        except Exception as exc:
            rec.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            log(f"{n}/{len(targets)} FAIL {issue} {rec['error']}")
        prior[issue] = rec
        RESULT.write_text(json.dumps(list(prior.values()), ensure_ascii=False, indent=1), encoding="utf-8")
        time.sleep(1.0)
    log("done " + str(Counter(r.get("status") for r in prior.values())))


if __name__ == "__main__":
    main()
