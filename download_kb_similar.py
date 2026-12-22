#!/usr/bin/env python3
"""Download the KB/Delpher newspaper issues that the Langka sweep cites but
that are not yet in the Gerwani queue (2,803 mpeg21 issues + 106 non-mpeg21
resolver URNs that are probed separately).

Same route and resume logic as download_delpher_issues.py:
  https://www.delpher.nl/nl/api/resource?identifier=<issue>&coll=ddd&operation=download&type=pdf
Throttled (1.2 s between issues, 1 worker). PDP "Access denied" = in-copyright
access control: recorded as pdp_denied and never retried. No challenge bypass.
Writes its own ledger so the Gerwani ledger is untouched.
"""
from __future__ import annotations

import fcntl
import threading
import hashlib
import json
import re
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "langka_similar" / "kb"
OUT.mkdir(parents=True, exist_ok=True)
FILES = OUT / "pdfs"
FILES.mkdir(exist_ok=True)
SRC = ROOT / "output" / "langka_similar" / "kb_new_issues.json"
LEDGER = OUT / "downloads.jsonl"
LOG = OUT / "download.log"
LOCK = OUT / "download.lock"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library)"
DELAY = 1.2

_lock = LOCK.open("w", encoding="utf-8")
try:
    fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    raise SystemExit("another KB downloader is running")


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def url_for(issue: str) -> str:
    return ("https://www.delpher.nl/nl/api/resource"
            f"?identifier={issue}&coll=ddd&operation=download&type=pdf")


def fetch(issue: str, s: requests.Session) -> dict:
    out = {"issue": issue}
    target = FILES / (re.sub(r"[^A-Za-z0-9._-]+", "_", issue) + ".pdf")
    part = target.with_suffix(".pdf.part")
    if target.exists() and target.read_bytes()[:5] == b"%PDF-":
        return dict(out, status="cached", file=str(target), bytes=target.stat().st_size)
    written = part.stat().st_size if part.exists() else 0
    try:
        headers = {"Range": f"bytes={written}-"} if written else None
        with s.get(url_for(issue), stream=True, timeout=(30, 300), allow_redirects=True,
                   headers=headers) as r:
            out["http_status"] = r.status_code
            ctype = (r.headers.get("content-type") or "").lower()
            if r.status_code not in (200, 206):
                body = (r.raw.read(400, decode_content=True) if r.raw else b"").decode("utf-8", "replace")
                if "Access denied by PDP" in body or "InCopyright" in body:
                    return dict(out, status="pdp_denied", server_body=body[:200])
                if r.status_code == 404:
                    return dict(out, status="not_found")
                return dict(out, status="http_error", server_body=body[:200])
            if "pdf" not in ctype:
                body = (r.raw.read(300, decode_content=True) if r.raw else b"").decode("utf-8", "replace")
                return dict(out, status="not_pdf", server_body=body[:200])
            if r.status_code == 200 and written:
                written = 0
            total = None
            cl = r.headers.get("content-length")
            if cl and cl.isdigit():
                total = int(cl) + written
            with part.open("ab" if (r.status_code == 206) else "wb") as fh:
                try:
                    for chunk in r.iter_content(512 * 1024):
                        if chunk:
                            fh.write(chunk)
                            written += len(chunk)
                except requests.exceptions.RequestException:
                    pass
        for _ in range(12):
            if total is not None and written >= total:
                break
            time.sleep(2)
            try:
                with s.get(url_for(issue), headers={"Range": f"bytes={written}-"},
                           stream=True, timeout=(30, 300)) as rr:
                    if rr.status_code not in (200, 206):
                        continue
                    with part.open("ab" if rr.status_code == 206 else "wb") as fh:
                        try:
                            for chunk in rr.iter_content(512 * 1024):
                                if chunk:
                                    fh.write(chunk)
                                    written += len(chunk)
                        except requests.exceptions.RequestException:
                            pass
            except requests.exceptions.RequestException:
                continue
        head = part.read_bytes()[:5] if part.exists() else b""
        if head != b"%PDF-":
            part.unlink(missing_ok=True)
            return dict(out, status="not_pdf")
        if total is not None and written != total:
            return dict(out, status="truncated", bytes=written, expected=total)
        part.replace(target)
        pages = len(PdfReader(str(target), strict=False).pages)
        return dict(out, status="downloaded", file=str(target), bytes=written, pages=pages,
                    sha256=hashlib.sha256(target.read_bytes()).hexdigest())
    except Exception as exc:
        return dict(out, status="error", error=f"{type(exc).__name__}: {exc}")


def main() -> None:
    issues = json.loads(SRC.read_text(encoding="utf-8"))
    keys = sorted(k for k in issues if "mpeg21" in k)
    done: dict[str, dict] = {}
    if LEDGER.exists():
        for line in LEDGER.open(encoding="utf-8"):
            r = json.loads(line)
            done[r["issue"]] = r
    pending = [k for k in keys if done.get(k, {}).get("status") not in
               {"downloaded", "cached", "pdp_denied", "not_found"}]
    free = shutil.disk_usage(FILES).free / 1e9
    log(f"issues={len(keys)} done={len(done)} pending={len(pending)} free_gb={free:.1f}")
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    write_lock = threading.Lock()
    counter = {"n": 0}

    def work(key: str) -> None:
        s = requests.Session()
        s.headers["User-Agent"] = UA
        if shutil.disk_usage(FILES).free / 1e9 < 15:
            log("STOP: free space under 15 GB")
            return
        row = fetch(key, s)
        row["record_urls"] = issues[key]
        with write_lock:
            done[key] = row
            with LEDGER.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            counter["n"] += 1
            log(f"{counter['n']}/{len(pending)} {row['status']:11s} {key} {row.get('bytes', 0) // 1024} KB")
        time.sleep(DELAY)

    log(f"workers={workers}")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for key in pending:
            pool.submit(work, key)
    log("done " + str(Counter(r.get("status") for r in done.values())))


if __name__ == "__main__":
    main()
