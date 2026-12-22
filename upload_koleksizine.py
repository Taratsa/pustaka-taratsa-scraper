#!/usr/bin/env python3
"""Upload the prepared koleksizine PDFs to Pustaka Taratsa (resumable)."""
from __future__ import annotations

import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import upload_19651966 as U  # noqa: E402

OUT = os.path.join(HERE, "output", "koleksizine")


def _refresh(s):
    try:
        return s.get(U.BASE + "/", timeout=30).status_code == 200
    except Exception:  # noqa: BLE001
        return False


U.refresh_session = _refresh
MANIFEST = os.path.join(OUT, "books_manifest.json")
LOG = os.path.join(OUT, "upload_log.jsonl")


def load_log() -> dict[str, dict]:
    rows = {}
    if os.path.exists(LOG):
        for line in open(LOG, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            rows[r["slug"]] = r  # last wins
    return rows


def main() -> int:
    rows = json.load(open(MANIFEST, encoding="utf-8"))
    done = load_log()
    queue = [r for r in rows
             if done.get(r["slug"], {}).get("status") not in ("uploaded", "exists", "failed_permanent")]
    print(f"manifest {len(rows)}; final {len(rows)-len(queue)}; queue {len(queue)}", flush=True)

    s = U.make_session()
    if not U.refresh_session(s):
        print("session not usable", flush=True)
        return 1
    print("session ok", flush=True)

    ok = exists = fail = 0
    for n, r in enumerate(queue, 1):
        title, path = r["title"], r["file"]
        if not os.path.exists(path):
            rec = {"slug": r["slug"], "title": title, "status": "missing_file"}
            open(LOG, "a").write(json.dumps(rec, ensure_ascii=False) + "\n")
            fail += 1
            continue
        try:
            chk = s.get(U.BASE + "/api/webhook/check",
                        params={"title": title, "format": "pdf"}, timeout=90)
            if chk.status_code != 200:
                raise RuntimeError(f"check http {chk.status_code}")
            data = chk.json()
        except Exception as exc:  # noqa: BLE001
            rec = {"slug": r["slug"], "title": title, "status": "check_transient",
                   "error": str(exc)[:120]}
            open(LOG, "a").write(json.dumps(rec, ensure_ascii=False) + "\n")
            continue
        hit = [x for x in data.get("results", []) if x.get("exact_match") and x.get("has_format")]
        if hit:
            rec = {"slug": r["slug"], "title": title, "status": "exists", "book": hit[0]["book_id"]}
            open(LOG, "a").write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(f"[{n}/{len(queue)}] EXISTS /book/{hit[0]['book_id']} {title[:50]}", flush=True)
            exists += 1
            continue
        res = U.upload_file(s, path)
        body = res.get("body") if isinstance(res.get("body"), dict) else {}
        bid = body.get("book_id")
        if not bid:
            rec = {"slug": r["slug"], "title": title, "status": "failed",
                   "http": res.get("http"), "body": str(res.get("body"))[:200]}
            open(LOG, "a").write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(f"[{n}/{len(queue)}] FAIL {res.get('http')} {str(res.get('body'))[:80]} {title[:40]}", flush=True)
            fail += 1
            continue
        time.sleep(2)
        page = s.get(f"{U.BASE}/book/{bid}/", timeout=60)
        good = page.status_code == 200 and f"/read/{bid}/pdf" in page.text
        rec = {"slug": r["slug"], "title": title, "status": "uploaded" if good else "unverified",
               "book": bid, "bytes": r.get("bytes")}
        open(LOG, "a").write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"[{n}/{len(queue)}] {'ok' if good else 'UNVERIFIED'} /book/{bid} {title[:50]}", flush=True)
        ok += good
        fail += (not good)
        if n % 20 == 0:
            s = U.make_session()
            U.refresh_session(s)
    print(f"done: uploaded={ok} exists={exists} failed={fail}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
