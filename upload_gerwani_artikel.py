#!/usr/bin/env python3
"""Upload the gerwani.logosid.app/artikel EPUBs via the shared uploader (epub-first)."""
from __future__ import annotations
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import upload_19651966 as U  # noqa: E402

OUT = os.path.join(HERE, "output", "gerwani_artikel")
U.OUT = OUT
U.MANIFEST = os.path.join(OUT, "books_manifest.json")
U.LOG = os.path.join(OUT, "upload_log.jsonl")
U.LOCK = os.path.join(OUT, "upload.lock")
U.TMP = os.path.join(OUT, "upload_tmp")
os.makedirs(OUT, exist_ok=True)

def refresh_session(s):
    try:
        return s.get(U.BASE + "/", timeout=30).status_code == 200
    except Exception:  # noqa: BLE001
        return False
U.refresh_session = refresh_session

if __name__ == "__main__":
    raise SystemExit(U.main())
