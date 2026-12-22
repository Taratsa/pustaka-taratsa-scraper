#!/usr/bin/env python3
"""Upload MPN/SIDAK OCR-transcription PDFs after exact format dedupe.

The files are text-only OCR transcriptions generated from the permitted
/arsip/page/<id>/sheet route. The disallowed scan-image route is never used.
"""
from __future__ import annotations

import fcntl
import importlib.util
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "langka_gerwani"
MANIFEST = OUT / "mpn_ocr_pdf_manifest.jsonl"
RESULT = OUT / "mpn_ocr_upload_result.json"
LOG = OUT / "mpn_ocr_upload.log"
LOCK = OUT / "mpn_ocr_upload.lock"
BASE = "https://pustaka.taratsa.id"
UA = "Hermes-Upload/1.0"

spec = importlib.util.spec_from_file_location("upload_helper", "/home/xx/data/apps/marxists-upload/upload_marxists.py")
if spec is None or spec.loader is None:
    raise RuntimeError("cannot load Taratsa upload helper")
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)

_lock = LOCK.open("w", encoding="utf-8")
try:
    fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    print("another MPN uploader is running; exiting", flush=True)
    raise SystemExit(0)


def log(message: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA})
    for key in ("cf_clearance", "session", "remember_token"):
        value = helper.ENV.get(key)
        if value:
            s.cookies.set(key, value, domain=".taratsa.id")
            if key != "cf_clearance":
                s.cookies.set(key, value, domain="pustaka.taratsa.id")
    return s


def pdf_available(result: dict) -> bool:
    formats = [str(value).lower() for value in (result.get("formats") or [])]
    return bool(result.get("has_format")) or any("pdf" in value for value in formats)


def exact_pdf_matches(payload: dict) -> list[dict]:
    return [
        row for row in (payload.get("results") or [])
        if row.get("exact_match") is True and pdf_available(row)
    ]


def check(s: requests.Session, title: str) -> tuple[int, list[dict], str]:
    response = s.get(
        BASE + "/api/webhook/check",
        params={"title": title, "format": "pdf"},
        timeout=90,
    )
    try:
        payload = response.json()
    except Exception:
        return response.status_code, [], response.text[:500]
    return response.status_code, exact_pdf_matches(payload), response.text[:500]


def upload(s: requests.Session, path: Path) -> tuple[int, str | None, str]:
    with path.open("rb") as fh:
        response = s.post(
            BASE + "/api/webhook/upload",
            files={"file": (path.name, fh, "application/pdf")},
            timeout=900,
        )
    match = re.search(r'"book_id"\s*:\s*(\d+)', response.text or "")
    if match:
        return response.status_code, match.group(1), response.text[:300]
    location = re.search(r"/book/(\d+)", response.text or "")
    return response.status_code, location.group(1) if location else None, response.text[:500]


def write_result(rows: list[dict]) -> None:
    # One final row per stable record identity; retries must not leave stale
    # failures in the status summary.
    latest = {row["record_id"]: row for row in rows}
    RESULT.write_text(json.dumps(list(latest.values()), ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> None:
    if not MANIFEST.exists():
        raise SystemExit(f"manifest missing: {MANIFEST}")
    rows = [json.loads(line) for line in MANIFEST.open(encoding="utf-8")]
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    prior: dict[str, dict] = {}
    if RESULT.exists():
        for row in json.loads(RESULT.read_text(encoding="utf-8")):
            prior[row["record_id"]] = row
    results = list(prior.values())
    s = session()
    attempted = 0
    log(f"queue={len(rows)} prior={len(prior)}")

    for number, item in enumerate(rows, 1):
        record_id = item["record_id"]
        if prior.get(record_id, {}).get("status") in {"ok", "exists"}:
            continue
        path = Path(item["file"])
        title = item["title"]
        row = {
            "record_id": record_id,
            "mpn_id": item.get("mpn_id"),
            "title": title,
            "source_page": item.get("source_page"),
            "langka_source": item.get("langka_source"),
            "file": str(path),
            "bytes": path.stat().st_size,
        }
        try:
            if not path.is_file() or path.read_bytes()[:5] != b"%PDF-":
                raise ValueError(f"invalid PDF: {path}")
            status, matches, body = check(s, title)
            if status != 200:
                row.update(status="check_transient", code=status, body=body)
                log(f"CHECK-{status} {record_id} {title[:90]}")
            elif matches:
                bid = matches[0].get("book_id") or matches[0].get("id")
                row.update(status="exists", book=str(bid) if bid is not None else None)
                log(f"EXISTS {record_id} /book/{row.get('book')} {title[:90]}")
            else:
                code, bid, response_body = upload(s, path)
                if bid:
                    pdf_response = s.get(f"{BASE}/read/{bid}/pdf", timeout=90, stream=True)
                    pdf_response.close()
                    row.update(status="ok", book=bid, read_status=pdf_response.status_code, code=code)
                    log(f"OK {number}/{len(rows)} {record_id} /book/{bid} read={pdf_response.status_code} {title[:80]}")
                else:
                    # A proxy timeout can hide a successful origin write. Check
                    # the title before recording it as a durable failure.
                    post_check_status, post_matches, _ = check(s, title)
                    if post_check_status == 200 and post_matches:
                        bid = post_matches[0].get("book_id") or post_matches[0].get("id")
                        row.update(status="exists", book=str(bid) if bid is not None else None, code=code)
                        log(f"POST-EXISTS {record_id} /book/{row.get('book')} {title[:80]}")
                    else:
                        row.update(status="NOT-SAVED", code=code, body=response_body)
                        log(f"NOT-SAVED {number}/{len(rows)} {record_id} HTTP {code} {title[:80]}")
        except Exception as exc:
            row.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            log(f"FAIL {record_id} {title[:80]} {row['error']}")
        results.append(row)
        prior[record_id] = row
        write_result(results)
        attempted += 1
        if limit and attempted >= limit:
            log(f"stopping after {attempted} (limit)")
            break
        time.sleep(1.5)

    latest = {row["record_id"]: row for row in results}
    log(f"done {Counter(row.get('status') for row in latest.values())}")


if __name__ == "__main__":
    main()
