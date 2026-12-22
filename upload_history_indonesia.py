#!/usr/bin/env python3
"""Upload the three marxists.org /history/indonesia/ EPUBs to Pustaka Taratsa.

Dedupe: authenticated /api/webhook/check on exact title + epub format.
Verify: anonymous GET /download/<id>/epub must start with PK (zip magic).
No Langka IDs are written into metadata.
"""
from __future__ import annotations

import importlib.util
import json
import re
import time
from pathlib import Path

import requests

OUT = Path("output/langka_similar/marxists_html")
MAN = OUT / "manifest.json"
RES = OUT / "upload_result.json"
LOG = OUT / "upload.log"
BASE = "https://pustaka.taratsa.id"

spec = importlib.util.spec_from_file_location(
    "upload_helper", "/home/xx/data/apps/marxists-upload/upload_marxists.py")
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


def log(m: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {m}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = "Hermes-Upload/1.0"
    for key in ("cf_clearance", "session", "remember_token"):
        value = helper.ENV.get(key)
        if value:
            s.cookies.set(key, value, domain=".taratsa.id")
            if key != "cf_clearance":
                s.cookies.set(key, value, domain="pustaka.taratsa.id")
    return s


def verify_epub(bid: str) -> tuple[int, str]:
    anon = requests.Session()
    anon.headers["User-Agent"] = "Hermes-Upload/1.0"
    r = anon.get(f"{BASE}/download/{bid}/epub", timeout=180, stream=True)
    head = b""
    if r.status_code == 200:
        for chunk in r.iter_content(4):
            head = chunk
            break
    r.close()
    return r.status_code, ("zip" if head[:2] == b"PK" else "not-zip")


def main() -> None:
    rows = json.loads(MAN.read_text(encoding="utf-8"))
    prior = {}
    if RES.exists():
        prior = {r["url"]: r for r in json.loads(RES.read_text(encoding="utf-8"))}
    s = session()
    log(f"total={len(rows)} prior={len(prior)}")
    for n, row in enumerate(rows, 1):
        if prior.get(row["url"], {}).get("status") in ("ok", "exists"):
            continue
        rec = {"url": row["url"], "title": row["title"], "bytes": row["bytes"]}
        try:
            chk = s.get(f"{BASE}/api/webhook/check",
                        params={"title": row["title"], "format": "epub"}, timeout=90)
            hits = [x for x in chk.json().get("results", [])
                    if x.get("exact_match")] if chk.status_code == 200 else None
            if hits is None:
                rec.update(status="check_transient", code=chk.status_code)
                log(f"CHECK-{chk.status_code} {row['title']}")
            elif hits:
                rec.update(status="exists", book=str(hits[0].get("book_id")))
                log(f"EXISTS {n}/{len(rows)} /book/{hits[0].get('book_id')} {row['title']}")
            else:
                p = Path(row["file"])
                with p.open("rb") as fh:
                    resp = s.post(f"{BASE}/api/webhook/upload",
                                  files={"file": (p.name, fh, "application/epub+zip")},
                                  timeout=600)
                m = re.search(r'"book_id"\s*:\s*(\d+)', resp.text or "")
                if m:
                    bid = m.group(1)
                    code, kind = verify_epub(bid)
                    rec.update(status="ok", book=bid, download_status=code, served=kind)
                    log(f"OK {n}/{len(rows)} /book/{bid} dl={code} {kind} {row['title']}")
                else:
                    rec.update(status="NOT-SAVED", code=resp.status_code,
                               body=(resp.text or "")[:200])
                    log(f"NOT-SAVED {n}/{len(rows)} {resp.status_code} {row['title']}")
        except Exception as exc:
            rec.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            log(f"FAIL {n}/{len(rows)} {row['url']} {rec['error'][:90]}")
        prior[row["url"]] = rec
        RES.write_text(json.dumps(list(prior.values()), ensure_ascii=False, indent=1),
                       encoding="utf-8")
        time.sleep(0.5)


if __name__ == "__main__":
    main()
