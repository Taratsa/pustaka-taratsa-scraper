#!/usr/bin/env python3
"""Download Delpher/KB newspaper issue PDFs for the Gerwani source queue.

Route (discovered from the Delpher viewer's own download menu):
  https://www.delpher.nl/nl/api/resource?identifier=<issue>&coll=ddd&operation=download&type=pdf
which redirects to resolver.kb.nl/resolve?urn=<issue>:pdf and serves the whole issue.

One file per ISSUE, not per article: many Langka article records point at the
same newspaper issue, so the issue identifier is the dedupe key.

The KB policy engine (PDP) refuses in-copyright issues with
"Access denied by PDP ... InCopyrightOnSite". That is an access-control decision,
not a crawler directive, so those are recorded as pdp_denied and left alone.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import re
import shutil
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "langka_gerwani"
MANIFEST = OUT / "source_manifest.jsonl"
QUEUE = OUT / "delpher_issue_queue.jsonl"
RESULT = OUT / "delpher_issue_downloads.jsonl"
LOG = OUT / "delpher_download.log"
LOCK = OUT / "delpher_download.lock"
FILES = OUT / "delpher_pdfs"
FILES.mkdir(exist_ok=True)

UA = (
    "PustakaTaratsa-Archiver/1.0 "
    "(https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
)
DELAY = 1.2

_lock = LOCK.open("w", encoding="utf-8")
try:
    fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    print("another Delpher downloader is running; exiting", flush=True)
    raise SystemExit(0)


def log(message: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def identifier(url: str) -> str | None:
    match = re.search(r"[?&](?:identifier|urn)=([^&]+)", url or "")
    return match.group(1) if match else None


def issue_key(ident: str) -> str:
    return re.sub(r":(a\d+|p\d+|c\d+|v\d+)$", "", ident)


def build_queue() -> list[dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for line in MANIFEST.open(encoding="utf-8"):
        row = json.loads(line)
        url = row.get("source_url") or ""
        if "delpher.nl" not in url and "resolver.kb.nl" not in url:
            continue
        ident = identifier(url)
        if not ident:
            continue
        grouped[issue_key(ident)].append(row)

    queue = []
    for key, rows in sorted(grouped.items()):
        ld = rows[0].get("ld") or {}
        part = ld.get("isPartOf")
        publication = (rows[0].get("kv") or {}).get("Terbitan") or (
            part.get("name") if isinstance(part, dict) else ""
        )
        dates = sorted(
            {str((r.get("ld") or {}).get("datePublished") or r.get("date") or "") for r in rows}
        )
        queue.append(
            {
                "issue": key,
                "collection": key.split(":")[0],
                "langka_ids": [r.get("id") for r in rows],
                "record_titles": [(r.get("ld") or {}).get("name") or r.get("title") for r in rows],
                "publication": publication,
                "dates": [d for d in dates if d],
                "source_urls": sorted({r.get("source_url") for r in rows}),
            }
        )
    return queue


def pdf_url(issue: str) -> str:
    return (
        "https://www.delpher.nl/nl/api/resource"
        f"?identifier={issue}&coll=ddd&operation=download&type=pdf"
    )


def download(row: dict, session: requests.Session) -> dict:
    issue = row["issue"]
    target = FILES / (re.sub(r"[^A-Za-z0-9._-]+", "_", issue) + ".pdf")
    out = dict(row)
    if target.exists() and target.stat().st_size > 1024 and target.read_bytes()[:5] == b"%PDF-":
        out.update(
            status="cached",
            file=str(target),
            bytes=target.stat().st_size,
            sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
        )
        return out
    free_gb = shutil.disk_usage(FILES).free / 1e9
    if free_gb < 3:
        out.update(status="no_space", free_gb=round(free_gb, 1))
        log(f"STOP: only {free_gb:.1f} GB free")
        raise SystemExit("disk full guard tripped")
    part = target.with_suffix(".pdf.part")
    try:
        # Cross-run resume: a killed run leaves a .part behind. Request the
        # remainder with Range and append, otherwise every restart wipes the
        # progress (these issues are 35-360 MB on a throttled link).
        written = part.stat().st_size if part.exists() else 0
        first = b""
        if written:
            first = part.read_bytes()[:16]
            if not first.startswith(b"%PDF-"):
                part.unlink(missing_ok=True)
                written = 0
                first = b""
        req_headers = {"Range": f"bytes={written}-"} if written else None
        with session.get(pdf_url(issue), stream=True, timeout=(30, 300),
                         allow_redirects=True, headers=req_headers) as response:
            out["http_status"] = response.status_code
            ctype = response.headers.get("content-type") or ""
            out["content_type"] = ctype
            if response.status_code not in (200, 206):
                body = response.raw.read(600, decode_content=True) if response.raw else b""
                text = body.decode("utf-8", "replace")
                out["server_body"] = text[:600]
                if "Access denied by PDP" in text:
                    out["status"] = "pdp_denied"
                    match = re.search(r"message=(InCopyright\w+|[\w ]+)", text)
                    out["pdp_reason"] = match.group(1) if match else "in copyright"
                elif response.status_code == 404:
                    out["status"] = "not_found"
                else:
                    out["status"] = "http_error"
                return out
            if "pdf" not in ctype.lower():
                text = response.raw.read(600, decode_content=True) if response.raw else b""
                out.update(status="not_pdf", server_body=text.decode("utf-8", "replace")[:600])
                return out
            with part.open("ab" if written else "wb") as fh:
                try:
                    for chunk in response.iter_content(1024 * 512):
                        if not chunk:
                            continue
                        if not first:
                            first = chunk[:16]
                        fh.write(chunk)
                        written += len(chunk)
                except requests.exceptions.RequestException:
                    pass  # stream dropped; resume below with Range
            expected = response.headers.get("content-length")
            total = int(expected) if expected and expected.isdigit() else None
            if total is not None and response.status_code == 206:
                total += written  # 206 content-length is the remainder only
            # Delpher honours byte-range requests, so resume instead of restarting.
            for _attempt in range(12):
                if total is None or written >= total:
                    break
                time.sleep(2)
                try:
                    with session.get(
                        pdf_url(issue),
                        headers={"Range": f"bytes={written}-"},
                        stream=True,
                        timeout=(30, 300),
                    ) as resume:
                        if resume.status_code not in (200, 206):
                            continue
                        if resume.status_code == 200:
                            written = 0
                        with part.open("ab" if resume.status_code == 206 else "wb") as fh:
                            try:
                                for chunk in resume.iter_content(1024 * 512):
                                    if chunk:
                                        fh.write(chunk)
                                        written += len(chunk)
                            except requests.exceptions.RequestException:
                                pass
                except requests.exceptions.RequestException:
                    continue
            if not first.startswith(b"%PDF-"):
                first = part.read_bytes()[:16] if part.exists() else b""
            if not first.startswith(b"%PDF-"):
                part.unlink(missing_ok=True)
                out.update(status="not_pdf", server_body=repr(first))
                return out
            if total is not None and written != total:
                # Keep the .part: the next run resumes from this offset instead of
                # re-downloading a 35-360 MB file from zero.
                out.update(status="truncated", bytes=written, expected=total)
                return out
            part.replace(target)
            pages = len(PdfReader(str(target), strict=False).pages)
            out.update(
                status="downloaded",
                file=str(target),
                bytes=written,
                pages=pages,
                sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                final_url=response.url,
            )
            return out
    except Exception as exc:
        part.unlink(missing_ok=True)
        out.update(status="error", error=f"{type(exc).__name__}: {exc}")
        return out


def main() -> None:
    queue = build_queue()
    with QUEUE.open("w", encoding="utf-8") as fh:
        for row in queue:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    done: dict[str, dict] = {}
    if RESULT.exists():
        for line in RESULT.open(encoding="utf-8"):
            item = json.loads(line)
            done[item["issue"]] = item
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    pending = [row for row in queue if done.get(row["issue"], {}).get("status") not in {"downloaded", "cached", "pdp_denied"}]
    if limit:
        pending = pending[:limit]
    log(f"issues={len(queue)} done={len(done)} pending={len(pending)} workers={workers}")

    write_lock = threading.Lock()
    counter = {"n": 0}

    def work(row: dict) -> None:
        session = requests.Session()
        session.headers.update({"User-Agent": UA})
        item = download(row, session)
        with write_lock:
            done[row["issue"]] = item
            with RESULT.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
            counter["n"] += 1
            log(
                f"{counter['n']}/{len(pending)} {item['status']:11s} {row['issue']} "
                f"{item.get('bytes', 0) // 1024} KB {row['publication'][:40]}"
            )
        time.sleep(DELAY)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for row in pending:
            pool.submit(work, row)

    log(f"done {Counter(v.get('status') for v in done.values())}")


if __name__ == "__main__":
    main()
