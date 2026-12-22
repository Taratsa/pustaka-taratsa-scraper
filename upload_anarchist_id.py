#!/usr/bin/env python3
"""Upload new id.anarchistlibraries.net EPUBs to Pustaka Taratsa.

Same gates as upload_ypkp1965.py, against this batch's own manifest and log:
  1. flock, one uploader at a time
  2. resume: slugs with a final status in this batch's log are skipped
  3. /api/webhook/check exact title + epub present => exists (not re-posted)
  4. fold -> validate -> POST /api/webhook/upload (Hermes-Upload/1.0)
  5. verify the live book page: title, author, publisher, epub format
A non-200 check is UNCHECKED (transient), never treated as missing.
"""
from __future__ import annotations

import fcntl
import html
import json
import os
import re
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upload_ypkp1965 as U  # noqa: E402  (fold_epub, validate_folded, check_title helpers)
from upload_sea import load_cookies, BASE  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output", "anarchist_id_new")
MANIFEST = os.path.join(OUT, "manifest.json")
LOG = os.path.join(OUT, "upload_log.jsonl")
LOCK = os.path.join(OUT, "upload.lock")
TMP = os.path.join(OUT, "upload_tmp")
FINAL = {"uploaded", "exists"}


def log_row(row: dict) -> None:
    row["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_done() -> dict:
    done = {}
    if os.path.exists(LOG):
        for line in open(LOG, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            done[r["slug"]] = r
    return done


def session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = "Hermes-Upload/1.0"
    for n, v in load_cookies().items():
        s.cookies.set(n, v, domain=".taratsa.id")
        s.cookies.set(n, v, domain="pustaka.taratsa.id")
    return s


def fold(v: str) -> str:
    """Compare in the same ASCII-folded space the server stores (NFKD, strip marks)."""
    import unicodedata
    v = unicodedata.normalize("NFKD", html.unescape(v or ""))
    v = "".join(c for c in v if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", v).strip().lower()


def verify_page(s: requests.Session, book_id: int, row: dict) -> list[str]:
    r = s.get(f"{BASE}/book/{book_id}/", timeout=60)
    if r.status_code != 200:
        return [f"page http {r.status_code}"]
    t = r.text
    problems = []
    tm = re.search(r'<h2 id="title">(.*?)</h2>', t, re.S)
    live_title = html.unescape(re.sub(r"<[^>]+>", "", tm.group(1))).strip() if tm else ""
    if not live_title:
        problems.append("title empty")
    am = re.search(r'<meta property="book:author" content="([^"]*)"', t)
    if not am or fold(am.group(1)) != fold(row["author"]):
        problems.append(f"author {am.group(1) if am else None!r} != {row['author']!r}")
    pm = re.search(r'<meta property="book:publisher" content="([^"]*)"', t)
    if not pm or fold(pm.group(1)) != fold(row["publisher"]):
        problems.append(f"publisher {pm.group(1) if pm else None!r} != {row['publisher']!r}")
    if "/read/" not in t or "epub" not in re.findall(r"/read/\d+/([a-z0-9]+)", t):
        problems.append("epub format missing on page")
    return problems


def main() -> int:
    os.makedirs(TMP, exist_ok=True)
    lock = open(LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another uploader is already running; exiting", flush=True)
        return 0

    rows = json.load(open(MANIFEST, encoding="utf-8"))
    done = load_done()
    queue = [r for r in rows if done.get(r["slug"], {}).get("status") not in FINAL]
    print(f"manifest {len(rows)}; final {len(rows) - len(queue)}; queue {len(queue)}", flush=True)

    s = session()
    counts = {"uploaded": 0, "exists": 0, "failed": 0, "unverified": 0, "transient": 0}
    for n, row in enumerate(queue, 1):
        slug, title = row["slug"], row["title"]
        src = os.path.join(OUT, "meta", f"{slug}.epub")
        try:
            data = U.check_title(s, title)
        except U.TransientCheckError as exc:
            log_row({"slug": slug, "title": title, "status": "check_transient", "error": str(exc)[:160]})
            counts["transient"] += 1
            continue
        except RuntimeError as exc:
            if "401" in str(exc):
                print("session expired at check; stopping for refresh", flush=True)
                break
            raise
        if U.already_has_format(data):
            log_row({"slug": slug, "title": title, "status": "exists"})
            counts["exists"] += 1
            continue

        folded = os.path.join(TMP, f"{slug}.epub")
        U.fold_epub(src, folded)
        try:
            U.validate_folded(folded)
        except Exception as exc:  # noqa: BLE001
            log_row({"slug": slug, "title": title, "status": "fold_invalid", "error": str(exc)[:160]})
            counts["failed"] += 1
            continue

        try:
            res = U.upload_file(s, folded)
        except requests.RequestException as exc:
            res = {"http": 0, "body": str(exc)[:150]}
        body = res.get("body")
        bid = body.get("book_id") if isinstance(body, dict) else None
        if res.get("http") != 200 or not bid:
            log_row({"slug": slug, "title": title, "status": "failed", "http": res.get("http"),
                     "body": str(body)[:200]})
            counts["failed"] += 1
            if res.get("http") in (401, 403):
                print("auth/session problem on upload; stopping", flush=True)
                break
            continue

        time.sleep(2.5)
        problems = verify_page(s, int(bid), row)
        if problems:
            log_row({"slug": slug, "title": title, "status": "unverified", "book_id": bid,
                     "problems": problems})
            counts["unverified"] += 1
        else:
            log_row({"slug": slug, "title": title, "status": "uploaded", "book_id": bid})
            counts["uploaded"] += 1
        print(f"[{n}/{len(queue)}] {bid} {counts}", flush=True)
        time.sleep(2.5)

    print("done", counts, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
