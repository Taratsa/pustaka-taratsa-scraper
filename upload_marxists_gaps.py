#!/usr/bin/env python3
"""Upload the marxists.org gap fillers: missing Suara Rakyat issues + Politik."""
from __future__ import annotations

import fcntl
import json
import time
from pathlib import Path

import upload_sea as U
import upload_ypkp1965 as L

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "marxists_gaps"
LOG = OUT / "upload_log.jsonl"
LOCK = OUT / "upload.lock"
UA = "Hermes-Upload/1.0"


def log(row: dict) -> None:
    row["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def done() -> dict:
    out = {}
    if LOG.exists():
        for line in LOG.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            out[r["key"]] = r
    return out


def upload_one(s, key: str, title: str, path: str, fmt: str) -> dict:
    try:
        chk = U.check(s, title, fmt)
    except U.TransientCheckError as exc:
        log({"key": key, "title": title, "status": "check_transient", "error": str(exc)})
        return {"status": "check_transient"}
    if U.already_has_format(chk):
        log({"key": key, "title": title, "status": "exists"})
        return {"status": "exists"}
    out = L.upload_file(s, path)
    body = out.get("body")
    bid = body.get("book_id") if isinstance(body, dict) else None
    if out.get("http") != 200 or not bid:
        log({"key": key, "title": title, "status": "failed",
             "error": f'http={out.get("http")} {str(body)[:180]}'})
        return {"status": "failed"}
    log({"key": key, "title": title, "status": "uploaded", "book_id": int(bid), "format": fmt})
    return {"status": "uploaded", "book_id": int(bid)}


def main() -> int:
    lock = open(LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another uploader is running")
        return 0
    s = L.make_session()
    finished = done()
    counts = {"uploaded": 0, "exists": 0, "failed": 0, "check_transient": 0}

    suara = json.load(open(OUT / "suara_manifest.json", encoding="utf-8"))
    for i, row in enumerate(suara, 1):
        key = "suara:" + row["date"] + ":" + row["no"]
        if finished.get(key, {}).get("status") in ("uploaded", "exists"):
            continue
        r = upload_one(s, key, row["title"], row["file"], "pdf")
        counts[r["status"]] = counts.get(r["status"], 0) + 1
        print(f"[suara {i}/{len(suara)}] {row['title'][:50]} -> {r}", flush=True)
        time.sleep(3)

    politik = OUT / "Politik_Tan_Malaka_1945.epub"
    key = "politik:1945"
    if not finished.get(key, {}).get("status") in ("uploaded", "exists"):
        r = upload_one(s, key, "Politik", str(politik), "epub")
        counts[r["status"]] = counts.get(r["status"], 0) + 1
        print("[politik]", r, flush=True)

    print("done", counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
