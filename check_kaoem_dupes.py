#!/usr/bin/env python3
"""Check every Kaoem Telapak title against the Pustaka Taratsa catalogue."""
from __future__ import annotations

import importlib.util
import json
import time
from pathlib import Path

OUT = Path(__file__).resolve().parent / "output" / "kaoemtelapak_publications"


def load_upload_module():
    spec = importlib.util.spec_from_file_location("upload_sea", Path(__file__).resolve().parent / "upload_sea.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    mod = load_upload_module()
    s = mod.make_session(mod.load_cookies())
    rows = [json.loads(x) for x in (OUT / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    ledger = OUT / "duplicate_check.jsonl"
    done = {}
    if ledger.exists():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                done[r["source_id"]] = r
    out = ledger.open("a", encoding="utf-8")
    for i, row in enumerate(rows, 1):
        sid = row["source_id"]
        if sid in done:
            continue
        rec = {"source_id": sid, "title": row["upload_title"], "checks": {}}
        for fmt in ("pdf", "epub"):
            try:
                r = s.get(
                    "https://pustaka.taratsa.id/api/webhook/check",
                    params={"title": row["upload_title"], "format": fmt},
                    timeout=45,
                )
                data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
                rec["checks"][fmt] = {
                    "status": r.status_code,
                    "exact_match": data.get("exact_match"),
                    "is_duplicate": data.get("is_duplicate"),
                    "count": data.get("count"),
                    "results": [
                        {"title": x.get("title"), "book_id": x.get("book_id") or x.get("id"), "url": x.get("url")}
                        for x in (data.get("results") or [])
                    ][:5],
                }
            except Exception as exc:  # noqa: BLE001
                rec["checks"][fmt] = {"error": str(exc)}
            time.sleep(0.35)
        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        out.flush()
        flag = "DUP" if any(v.get("exact_match") for v in rec["checks"].values()) else "new"
        print(f"{i}/{len(rows)} {flag} {sid} {row['upload_title'][:66]}", flush=True)
    out.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
