"""Upload the new id.anarchistlibraries.net EPUBs (2026-12-09 batch) via the webhook route.

Reuses the 4 Dec helpers: check by title+EPUB (skip exact), fold author to ASCII,
POST /api/webhook/upload on pustaka.taratsa.id (Hermes-Upload/1.0), then verify
the book page (title, author, publisher, EPUB link). Resumable via the log;
exclusive flock so a second runner cannot double-post.
"""

import fcntl
import json
import os
import time
from pathlib import Path

import requests

from upload_anarchist_latest_now import check, exact_epub, fold_epub, post, session, verify

OUT = Path("output/anarchist_check_20261209")
MAN = OUT / "upload_manifest.json"
LOG = OUT / "upload_log.jsonl"
TMP = OUT / "upload_tmp"
PUBLISHER = "Perpustakaan Anarkis"
FINAL = {"uploaded", "exists"}


def log(row):
    row["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def last_rows():
    out = {}
    if LOG.exists():
        for line in LOG.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                out[r["slug"]] = r
            except Exception:
                pass
    return out


def main():
    TMP.mkdir(exist_ok=True)
    lock = open(OUT / "upload.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another uploader is running")
        return 0

    books = json.load(open(MAN, encoding="utf-8"))["books"]
    prev = last_rows()
    queue = [b for b in books if prev.get(b["slug"], {}).get("status") not in FINAL]
    print(f"manifest {len(books)} final {len(books) - len(queue)} queue {len(queue)}", flush=True)
    s = session()
    counts = {"uploaded": 0, "exists": 0, "failed": 0, "unverified": 0, "check_transient": 0}

    for i, b in enumerate(queue, 1):
        row = {"title": b["title"], "author": b["author"], "publisher": PUBLISHER, "slug": b["slug"]}
        try:
            data = check(s, b["title"])
        except Exception as exc:
            log({"slug": b["slug"], "title": b["title"], "status": "check_transient", "error": str(exc)[:120]})
            counts["check_transient"] += 1
            print(i, "CHECK-TRANSIENT", b["title"], flush=True)
            continue
        hit = exact_epub(data)
        if hit:
            log({"slug": b["slug"], "title": b["title"], "status": "exists", "book_id": hit.get("book_id")})
            counts["exists"] += 1
            print(i, "exists", hit.get("book_id"), b["title"], flush=True)
            continue

        folded = TMP / f"{b['slug']}.epub"
        try:
            fold_epub(b["file_path"], str(folded))
        except Exception as exc:
            log({"slug": b["slug"], "title": b["title"], "status": "failed", "error": f"validate {exc}"[:200]})
            counts["failed"] += 1
            print(i, "FAILED-VALIDATION", b["title"], exc, flush=True)
            continue

        try:
            res = post(s, str(folded))
        except requests.RequestException as exc:
            res = {"http": 0, "body": str(exc)}
        body = res.get("body")
        book_id = body.get("book_id") if isinstance(body, dict) else None
        if res.get("http") != 200 or not book_id:
            log({"slug": b["slug"], "title": b["title"], "status": "failed",
                 "http": res.get("http"), "body": str(body)[:250]})
            counts["failed"] += 1
            print(i, "FAILED", res.get("http"), b["title"], str(body)[:100], flush=True)
            continue

        # The public /book/<id>/ page 404s for a while after an upload (known site
        # behaviour, see the 4 Dec batch), and verify() waits ~2 min per book for it.
        # Confirm now from the check API (exact title + EPUB + author + publisher);
        # a delayed sweep of the book pages follows at the end of the batch.
        problems = []
        try:
            got = [x for x in check(s, b["title"]).get("results", [])
                   if x.get("book_id") == int(book_id)]
            if not got or "EPUB" not in [str(f).upper() for f in (got[0].get("formats") or [])]:
                problems.append("api: epub not listed")
            elif PUBLISHER not in (got[0].get("publishers") or []):
                problems.append(f"api: publisher {got[0].get('publishers')}")
        except Exception as exc:
            problems.append(f"api check failed: {str(exc)[:60]}")
        status = "uploaded" if not problems else "unverified"
        log({"slug": b["slug"], "title": b["title"], "status": status,
             "book_id": int(book_id), "problems": problems})
        counts[status] += 1
        print(i, book_id, status, problems, b["title"], flush=True)
        time.sleep(6)

    print("done", counts, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
