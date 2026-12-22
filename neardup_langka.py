#!/usr/bin/env python3
"""Post-batch near-duplicate scan (skill pustaka-taratsa-upload step 9): for every uploaded title, search the public
/search page and flag a *different* book id whose normalised title is similar (>=0.70) and that carries the same format.
Read-only. Our own uploaded ids are excluded."""
import difflib, html, json, re, time, unicodedata, sys
from pathlib import Path

sys.path.insert(0, "/home/xx/data/apps/agraria-upload")
import upload_agraria as u

ROOT = Path(__file__).parent / "output" / "langka_colonial"
OUT = ROOT / "neardup.jsonl"


def norm(t):
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def main():
    M = json.load(open(ROOT / "manifest.json"))
    rows = [json.loads(l) for l in open(ROOT / "upload_log.jsonl")]
    last = {r["file"]: r for r in rows}
    ours = {str(r["book"]) for r in last.values() if r.get("book")}
    done = set()
    if OUT.exists():
        done = {json.loads(l)["primary_id"] for l in open(OUT)}
    s, _ = u.new_session()
    with OUT.open("a") as f:
        for m in M:
            if m["primary_id"] in done: continue
            r = last.get(m["file"], {})
            if r.get("status") not in ("uploaded", "exists"): continue
            try:
                t = s.get(u.BASE + "/search", params={"query": m["title"][:120]}, timeout=40).text
            except Exception as e:
                f.write(json.dumps({"primary_id": m["primary_id"], "error": str(e)}) + "\n"); continue
            hits = re.findall(r'href="/book/(\d+)/?"[^>]*>\s*([^<]{2,200})', t)
            nt = norm(m["title"]); cands = []
            for bid, title in hits:
                if bid in ours: continue
                rt = norm(html.unescape(title))
                if not rt: continue
                ratio = difflib.SequenceMatcher(None, rt, nt).ratio()
                if ratio >= 0.70: cands.append((round(ratio, 2), bid, title.strip()[:80]))
            rec = {"primary_id": m["primary_id"], "title": m["title"], "book": r.get("book"),
                   "candidates": sorted(cands, reverse=True)[:3]}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
            time.sleep(0.7)
    print("done", flush=True)


main()
