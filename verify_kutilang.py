#!/usr/bin/env python3
"""Verify the uploaded Kutilang/Suropati/Waspada records against the live API."""
import json
import time
from pathlib import Path

import requests

BASE = "https://pustaka.taratsa.id"
COOKIES = Path.home() / ".hermes/skills/productivity/pustaka-taratsa-upload/cookies.env"
BASE_DIR = Path(__file__).resolve().parent / "output/majalah_kutilang_gdrive"


def session() -> requests.Session:
    ck = {}
    for line in COOKIES.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            ck[k.strip()] = v.strip()
    s = requests.Session()
    s.headers["User-Agent"] = "Hermes-Upload/1.0"
    for k, v in ck.items():
        s.cookies.set(k, v, domain=".taratsa.id")
        s.cookies.set(k, v, domain="pustaka.taratsa.id")
    return s


def main() -> int:
    s = session()
    rows = [json.loads(l) for l in (BASE_DIR / "prepare_manifest.jsonl").read_text().splitlines() if l.strip()]
    ledger = {}
    for line in (BASE_DIR / "upload_ledger.jsonl").read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            ledger[r["title"]] = r

    bad, ok = [], []
    for r in rows:
        led = ledger.get(r["title"], {})
        book_id = led.get("book_id")
        for attempt in range(3):
            resp = s.get(BASE + "/api/webhook/check", params={"title": r["title"], "format": "pdf"}, timeout=60)
            if resp.status_code == 200:
                break
            time.sleep(2 * (attempt + 1))
        body = resp.json() if resp.status_code == 200 else {}
        hits = [h for h in (body.get("results") or []) if h.get("book_id") == book_id]
        hit = hits[0] if hits else (body.get("results") or [{}])[0]
        checks = {
            "exact": bool(hit.get("exact_match")),
            "pdf": hit.get("has_format") is True or "PDF" in (hit.get("formats") or []),
            "publisher": (hit.get("publishers") or [None])[0] == r["publisher"],
            "author": (hit.get("authors") or [None])[0] == r["author"],
            "language": (hit.get("languages") or [None])[0] == r["language"],
        }
        rec = {"title": r["title"], "book_id": book_id, "checks": checks,
               "server": {k: hit.get(k) for k in ("authors", "publishers", "languages", "title", "url")}}
        (ok if all(checks.values()) else bad).append(rec)
        time.sleep(0.6)

    print(f"verified {len(ok)}/{len(rows)} fully; problems {len(bad)}")
    for b in bad:
        print("  BAD:", b["title"], b["checks"], b["server"])
    print("ids:", sorted(x["book_id"] for x in ok + bad if x["book_id"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
