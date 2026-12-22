#!/usr/bin/env python3
"""Khastara newspaper FILE LISTINGS (metadata only) via Camoufox (camofox-browser on :9377).

One /inlis/collection-files call per newspaper catId (26 titles). Raw JSON saved under
output/langka_colonial/khastara_news/. Never touches file-opac.perpusnas.go.id or the proxy/file route (no PDF bytes).
Resumable (skips catIds already saved), 6 s between calls, stops after 3 consecutive failures."""
import json, re, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).parent / "output" / "langka_colonial"
OUT = ROOT / "khastara_news"; OUT.mkdir(exist_ok=True)
B = "http://127.0.0.1:9377"
USER = "hermes-langka"


def post(path, body, timeout=120):
    r = urllib.request.Request(B + path, data=json.dumps(body).encode(), headers={"content-type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return json.loads(f.read())


def main():
    D = [json.loads(l) for l in open(ROOT / "detail.jsonl")]
    cats = sorted({re.search(r"catId=(\d+)", d["source_url"]).group(1) for d in D if "khastara" in (d.get("source_url") or "")})
    tab = open("/tmp/khtab.txt").read().strip()
    fails = 0; log = open(OUT / "run.log", "a")
    for n, c in enumerate(cats, 1):
        dst = OUT / f"files_{c}.json"
        if dst.exists() and dst.stat().st_size > 100: continue
        expr = ("(async()=>{const t0=Date.now();const r=await fetch('https://khastara-api.perpusnas.go.id/inlis/collection-files?id=%s',"
                "{credentials:'omit'});const txt=await r.text();return JSON.stringify({status:r.status,ms:Date.now()-t0,body:txt});})()" % c)
        try:
            res = post(f"/tabs/{tab}/evaluate", {"userId": USER, "expression": expr, "timeoutMs": 110000}, timeout=130)
            v = json.loads(res["result"])
            if v["status"] == 200:
                dst.write_text(v["body"]); fails = 0
                j = json.loads(v["body"]); files = ((j.get("data") or {}).get("files")) or []
                msg = f"{n}/{len(cats)} cat {c}: 200 {v['ms']}ms {len(v['body'])} bytes, {len(files)} file rows"
            else:
                fails += 1; msg = f"{n}/{len(cats)} cat {c}: HTTP {v['status']} {v['ms']}ms"
        except Exception as e:
            fails += 1; msg = f"{n}/{len(cats)} cat {c}: ERR {type(e).__name__} {str(e)[:80]}"
        print(msg, flush=True); log.write(msg + "\n"); log.flush()
        if fails >= 3: print("3 consecutive failures: stopping", flush=True); break
        time.sleep(6)
    print("done", flush=True)


main()
