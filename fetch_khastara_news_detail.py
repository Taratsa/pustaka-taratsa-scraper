#!/usr/bin/env python3
"""Fetch Khastara catalogue detail records (metadata only) for the 26 newspaper titles.
Direct API call with the Taratsa UA + Referer; no browser needed (verified 200 in ~0.3 s)."""
import json, os, re, time, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).parent / "output" / "langka_colonial"
OUT = ROOT / "khastara_news" / "detail"; OUT.mkdir(parents=True, exist_ok=True)
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"

D = [json.loads(l) for l in open(ROOT / "detail.jsonl")]
cats = sorted({re.search(r"catId=(\d+)", d["source_url"]).group(1) for d in D if "khastara" in (d.get("source_url") or "")})
ok = 0
for c in cats:
    p = OUT / f"detail_{c}.json"
    if p.exists() and p.stat().st_size > 200:
        ok += 1; continue
    for a in range(3):
        try:
            req = urllib.request.Request(f"https://khastara-api.perpusnas.go.id/inlis/collection-detail?id={c}",
                                         headers={"User-Agent": UA, "Referer": "https://khastara.perpusnas.go.id/"})
            b = urllib.request.urlopen(req, timeout=45).read()
            p.write_bytes(b); ok += 1; break
        except Exception as e:
            print(c, "attempt", a + 1, type(e).__name__, str(e)[:60], flush=True)
            time.sleep(3 * (a + 1))
    time.sleep(1.5)
print("detail saved", ok, "/", len(cats), flush=True)
j = json.load(open(OUT / "detail_380927.json"))
print(json.dumps(j["data"]["detail"], ensure_ascii=False, indent=1)[:1400], flush=True)
