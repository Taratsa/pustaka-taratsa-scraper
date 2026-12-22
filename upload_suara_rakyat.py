#!/usr/bin/env python3
"""Upload the 16 new Suara Rakyat issues to Pustaka Taratsa.

- dedupe: authenticated /api/webhook/check on the exact title (title format
  mirrors the 10 existing Pustaka Suara Rakyat records)
- metadata embedded before upload; no Langka ID (operator instruction)
- verification through /download/<id>/pdf fetched anonymously (the uploader's
  cookies 403 that route); requires %PDF- bytes
- source PDF is deleted only after that verification passes
"""
from __future__ import annotations

import fcntl
import hashlib
import importlib.util
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

import requests

OUT = Path("output/langka_similar/marxists")
MANIFEST = OUT / "manifest.jsonl"
RESULT = OUT / "upload_result.json"
LOG = OUT / "upload.log"
LOCK = OUT / "upload.lock"
EMB = OUT / "embedded"
EMB.mkdir(parents=True, exist_ok=True)
BASE = "https://pustaka.taratsa.id"

spec = importlib.util.spec_from_file_location(
    "upload_helper", "/home/xx/data/apps/marxists-upload/upload_marxists.py")
if spec is None or spec.loader is None:
    raise SystemExit("cannot load helper")
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
from pustaka.pdf import embed_pdf_metadata  # noqa: E402

_lock = LOCK.open("w", encoding="utf-8")
try:
    fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    print("another uploader is running; exiting", flush=True)
    raise SystemExit(0)


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = "Hermes-Upload/1.0"
    for key in ("cf_clearance", "session", "remember_token"):
        value = helper.ENV.get(key)
        if value:
            s.cookies.set(key, value, domain=".taratsa.id")
            if key != "cf_clearance":
                s.cookies.set(key, value, domain="pustaka.taratsa.id")
    return s


def verify(bid: str) -> tuple[int, str]:
    anon = requests.Session()
    anon.headers["User-Agent"] = "Hermes-Upload/1.0"
    r = anon.get(f"{BASE}/download/{bid}/pdf", timeout=300, stream=True)
    head = b""
    if r.status_code == 200:
        for chunk in r.iter_content(8):
            head = chunk
            break
    r.close()
    return r.status_code, ("pdf" if head.startswith(b"%PDF-") else "not-pdf")


def main() -> None:
    rows = [json.loads(l) for l in MANIFEST.open(encoding="utf-8")]
    prior: dict[str, dict] = {}
    if RESULT.exists():
        for row in json.loads(RESULT.read_text(encoding="utf-8")):
            prior[row["iso"]] = row
    todo = [r for r in rows if prior.get(r["iso"], {}).get("status") not in {"ok", "exists"}]
    log(f"total={len(rows)} prior={len(prior)} todo={len(todo)}")
    s = session()
    for n, row in enumerate(todo, 1):
        title = row["title"]
        rec = {"iso": row["iso"], "title": title, "bytes": row.get("bytes")}
        try:
            chk = s.get(f"{BASE}/api/webhook/check",
                        params={"title": title, "format": "pdf"}, timeout=90)
            hits = [x for x in chk.json().get("results", [])
                    if x.get("exact_match") and x.get("has_format")] if chk.status_code == 200 else None
            if hits is None:
                rec.update(status="check_transient", code=chk.status_code)
                log(f"CHECK-{chk.status_code} {title}")
            elif hits:
                rec.update(status="exists", book=str(hits[0].get("book_id")))
                log(f"EXISTS {n}/{len(todo)} /book/{hits[0].get('book_id')} {title}")
            else:
                src = Path(row["file"])
                dst = EMB / src.name
                if not dst.exists() or dst.stat().st_size != src.stat().st_size:
                    import shutil
                    shutil.copy2(src, dst)
                    embed_pdf_metadata(
                        str(dst), title=title, author="PKI",
                        publisher="", publication_date=row["iso"],
                        description=("Suara Rakyat, edisi " + row["label"] +
                                     ". Terbitan Partai Komunis Indonesia (PKI). "
                                     "Sumber digital: Marxists Internet Archive, "
                                     "Seksi Bahasa Indonesia."),
                        keywords="Suara Rakyat; PKI; persila 1921; marxists.org; Indonesia",
                    )
                with dst.open("rb") as fh:
                    resp = s.post(f"{BASE}/api/webhook/upload",
                                  files={"file": (dst.name, fh, "application/pdf")}, timeout=900)
                m = re.search(r'"book_id"\s*:\s*(\d+)', resp.text or "")
                if m:
                    bid = m.group(1)
                    code, kind = verify(bid)
                    rec.update(status="ok", book=bid, download_status=code, served=kind,
                               sha256=hashlib.sha256(dst.read_bytes()).hexdigest())
                    log(f"OK {n}/{len(todo)} /book/{bid} dl={code} {kind} {title}")
                    if code == 200 and kind == "pdf":
                        Path(row["file"]).unlink(missing_ok=True)
                else:
                    rec.update(status="NOT-SAVED", code=resp.status_code,
                               body=(resp.text or "")[:200])
                    log(f"NOT-SAVED {n}/{len(todo)} {resp.status_code} {title}")
        except Exception as exc:
            rec.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            log(f"FAIL {n}/{len(todo)} {row['iso']} {rec['error'][:100]}")
        prior[row["iso"]] = rec
        RESULT.write_text(json.dumps(list(prior.values()), ensure_ascii=False, indent=1),
                          encoding="utf-8")
        time.sleep(0.5)
    log("done " + str(Counter(r.get("status") for r in prior.values())))


if __name__ == "__main__":
    main()
