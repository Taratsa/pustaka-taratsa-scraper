#!/usr/bin/env python3
"""Upload Subkultur Indonesia EPUBs using the shared 19651966 uploader.

Patches the module-level paths/publisher, then runs its main() unchanged:
flock, resume log, format-aware check, upload, page verification.
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import upload_19651966 as U  # noqa: E402

OUT = os.path.join(HERE, "output", "subkulturindonesia")
U.OUT = OUT
U.MANIFEST = os.path.join(OUT, "books_manifest.json")
U.LOG = os.path.join(OUT, "upload_log.jsonl")
U.LOCK = os.path.join(OUT, "upload.lock")
U.TMP = os.path.join(OUT, "upload_tmp")
U.PUBLISHER = "Subkultur Indonesia"


def refresh_session(s):
    """The fork moved the CSRF token out of a hidden input; the webhook
    upload endpoint is CSRF-exempt, so a 200 landing page is enough."""
    try:
        return s.get(U.BASE + "/", timeout=30).status_code == 200
    except Exception:  # noqa: BLE001
        return False


U.refresh_session = refresh_session


if __name__ == "__main__":
    raise SystemExit(U.main())
