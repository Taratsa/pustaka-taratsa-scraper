#!/usr/bin/env python3
"""Fetch a Khastara worksheet listing (collection-list) to a raw JSON file.

Usage:
    uv run python fetch_khastara_listing.py --worksheet Manuskrip --out output/khastara_manuskrip/inputs/manuskrip-rows-raw.json
    uv run python fetch_khastara_listing.py --worksheet "Terbitan Berkala" --out output/khastara_terbitan_berkala/inputs/terbitan-rows-raw.json

One request at a time with --pause. Resumable at page granularity: writes
<out>.progress.json after each page and continues from the next page on restart.
"""
from __future__ import annotations
import argparse, json, pathlib, time, urllib.parse, urllib.request

API = "https://khastara-api.perpusnas.go.id"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
HEADERS = {"User-Agent": UA, "Accept": "application/json", "Referer": "https://khastara.perpusnas.go.id/"}


def get_json(url: str, timeout: float = 90) -> dict:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worksheet", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--per-page", type=int, default=100)
    ap.add_argument("--pause", type=float, default=1.0)
    ap.add_argument("--max-seconds", type=float, default=0)
    ap.add_argument("--start-wait", type=float, default=0)
    a = ap.parse_args()

    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    prog_path = out.with_suffix(".progress.json")
    rows: list = []
    page = 1
    total = None
    if prog_path.exists():
        p = json.loads(prog_path.read_text())
        rows = p["rows"]; page = p["next_page"]; total = p.get("total")
        print(f"resume: {len(rows)} rows, next page {page}", flush=True)

    t0 = time.time()
    while True:
        if a.max_seconds and time.time() - t0 > a.max_seconds:
            print("max-seconds reached; stop at page", page, flush=True)
            break
        q = urllib.parse.urlencode({"worksheet_name": a.worksheet, "per_page": a.per_page, "page": page})
        try:
            j = get_json(f"{API}/inlis/collection-list?{q}")
        except Exception as e:
            print(f"page {page}: ERR {type(e).__name__}: {str(e)[:120]}", flush=True)
            time.sleep(5); continue
        data = j.get("data") or []
        meta = j.get("meta") or {}
        total = meta.get("total", total)
        rows.extend(data)
        print(f"page {page}: +{len(data)} rows (have {len(rows)}{'/' + str(total) if total else ''})", flush=True)
        prog_path.write_text(json.dumps({"rows": rows, "next_page": page + 1, "total": total}, ensure_ascii=False))
        page += 1
        if not data or (total is not None and len(rows) >= int(total)):
            break
        time.sleep(a.pause)

    out.write_text(json.dumps(rows, ensure_ascii=False))
    ids = {str(r.get("catalog_id")) for r in rows}
    print(f"saved {len(rows)} rows, {len(ids)} unique catalog ids -> {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
