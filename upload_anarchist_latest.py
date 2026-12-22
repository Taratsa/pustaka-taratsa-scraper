#!/usr/bin/env python3
"""Upload the new id.anarchistlibraries.net EPUBs to Pustaka Taratsa.

Gates: flock, resume, exact-title check before POST, fold+validate, verify the
live page on the canonical host (numeric URLs 404/301 for a few minutes).
"""
from __future__ import annotations

import fcntl
import html
import json
import os
import re
import sys
import time
import unicodedata

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upload_ypkp1965 as U  # noqa: E402
from upload_sea import load_cookies, BASE  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output", "anarchist_latest")
MANIFEST = os.path.join(OUT, "manifest.json")
LOG = os.path.join(OUT, "upload_log.jsonl")
LOCK = os.path.join(OUT, "upload.lock")
TMP = os.path.join(OUT, "upload_tmp")
SKIP = os.path.join(OUT, "dup_skip.json")
CANON = "https://pustaka.taratsa.id"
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
    v = unicodedata.normalize("NFKD", html.unescape(v or ""))
    v = "".join(c for c in v if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", v).strip().lower()


def verify_page(s: requests.Session, book_id: int, row: dict, attempts: int = 3, pause: int = 10) -> list[str]:
    r = None
    for attempt in range(attempts):
        r = s.get(f"{CANON}/book/{book_id}/", timeout=60, allow_redirects=True)
        if r.status_code == 200:
            break
        time.sleep(pause)
    if r is None:
        return ["page none"]
    if r.status_code != 200:
        # Numeric URLs 404 for a few minutes after creation; not a content defect.
        return [f"pending_verify http {r.status_code}"]
    t = r.text
    problems = []
    tm = re.search(r'<h2 id="title">(.*?)</h2>|<h1[^>]*>(.*?)</h1>', t, re.S)
    live_title = html.unescape(re.sub(r"<[^>]+>", "", (tm.group(1) or tm.group(2)) if tm else "")).strip()
    if not live_title:
        problems.append("title empty")
    elif fold(live_title) != fold(row["title"]):
        problems.append(f"title {live_title!r} != {row['title']!r}")
    authors = re.findall(r'<meta property="book:author" content="([^"]*)"', t)
    if not authors:
        problems.append("author empty")
    elif not any(fold(a) == fold(row["author"]) for a in authors):
        problems.append(f"author {authors} != {row['author']!r}")
    pm = re.search(r'<meta property="book:publisher" content="([^"]*)"', t)
    if not pm or fold(pm.group(1)) != fold(row["publisher"]):
        problems.append(f"publisher {pm.group(1) if pm else None!r} != {row['publisher']!r}")
    if "epub" not in re.findall(r"/read/\d+/([a-z0-9]+)", t):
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
    skip = set(json.load(open(SKIP, encoding="utf-8"))) if os.path.exists(SKIP) else set()
    done = load_done()
    queue = [r for r in rows if r["slug"] not in skip
             and done.get(r["slug"], {}).get("status") not in FINAL]
    print(f"manifest {len(rows)}; dup-skip {len(skip)}; final {len(rows) - len(queue) - len(skip)}; queue {len(queue)}", flush=True)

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

        problems = verify_page(s, int(bid), row)
        if problems and problems[0].startswith("pending_verify"):
            log_row({"slug": slug, "title": title, "status": "pending_verify", "book_id": int(bid),
                     "problems": problems})
            counts["pending_verify"] = counts.get("pending_verify", 0) + 1
        elif problems:
            log_row({"slug": slug, "title": title, "status": "unverified", "book_id": bid,
                     "problems": problems})
            counts["unverified"] += 1
        else:
            log_row({"slug": slug, "title": title, "status": "uploaded", "book_id": int(bid)})
            counts["uploaded"] += 1
        print(f"[{n}/{len(queue)}] {bid} {counts}", flush=True)
        time.sleep(2.5)

    print("done", counts, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
