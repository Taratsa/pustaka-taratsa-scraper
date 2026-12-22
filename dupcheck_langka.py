#!/usr/bin/env python3
"""READ-ONLY duplicate check of manifest.json against Taratsa (/api/webhook/check). Posts nothing.

Rules (skill pustaka-taratsa-upload): non-200 => UNCHECKED (never MISSING); 5xx/429 retried with backoff;
exact_match AND has_format => EXISTS; exact but no format => MISSING(other format present);
count>=10 (results capped at 10) with no confirmed match => SUSPICIOUS; no exact => walk all results for a
normalised-title hit; count==0 => MISSING."""
import json, re, time, unicodedata, difflib, requests
from pathlib import Path

ROOT = Path(__file__).parent / "output" / "langka_colonial"
BASE = "https://old-pustaka.taratsa.id"
ENV = dict(l.strip().split("=", 1) for l in open("/home/xx/.hermes/skills/productivity/pustaka-taratsa-upload/cookies.env") if "=" in l)
OUT = ROOT / "dupcheck.jsonl"


def sess():
    s = requests.Session(); s.headers["User-Agent"] = "Hermes-Upload/1.0"
    for k in ("cf_clearance", "session", "remember_token"):
        s.cookies.set(k, ENV[k], domain=".taratsa.id" if k == "cf_clearance" else "old-pustaka.taratsa.id")
    return s


def norm(t):
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def check(s, title, author):
    p = {"title": title[:300], "format": "pdf"}
    # NOTE: the author= filter makes /api/webhook/check return HTTP 500 (verified 2026-11-24); title+format only.
    for a in range(5):
        try:
            r = s.get(BASE + "/api/webhook/check", params=p, timeout=60)
        except Exception as e:
            time.sleep(5 * (a + 1)); continue
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(10 * (a + 1)); continue
        return r
    return None


def verdict(title, j):
    res = j.get("results", []); n = j.get("count", len(res)); nt = norm(title)
    ex = [b for b in res if b.get("exact_match")]
    if any(b.get("has_format") for b in ex): return "EXISTS", ex[0]
    hit = [b for b in res if norm(b.get("title")) == nt and b.get("has_format")]
    if hit: return "EXISTS", hit[0]
    if ex or [b for b in res if norm(b.get("title")) == nt]: return "MISSING_OTHER_FORMAT", (ex or res)[0]
    near = [b for b in res if difflib.SequenceMatcher(None, norm(b.get("title")), nt).ratio() >= 0.85 and b.get("has_format")]
    if n >= 10 and len(res) >= 10: return "SUSPICIOUS_CAPPED", (near or res)[0]
    if near: return "NEAR_DUPLICATE", near[0]
    return "MISSING", None


def main():
    M = json.load(open(ROOT / "manifest.json"))
    done = {}
    if OUT.exists():
        for l in open(OUT):
            r = json.loads(l)
            if r["verdict"] != "UNCHECKED": done[r["file"]] = r
    s = sess()
    with OUT.open("a") as f:
        for n, m in enumerate(M, 1):
            if m["file"] in done: continue
            r = check(s, m["title"], m.get("author") or "")
            if r is None or r.status_code != 200:
                rec = {"file": m["file"], "primary_id": m["primary_id"], "title": m["title"], "verdict": "UNCHECKED",
                       "http": getattr(r, "status_code", None)}
            else:
                v, b = verdict(m["title"], r.json())
                rec = {"file": m["file"], "primary_id": m["primary_id"], "title": m["title"], "verdict": v,
                       "count": r.json().get("count"), "match": ({k: b.get(k) for k in ("book_id", "title", "formats", "authors")} if b else None)}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
            if n % 40 == 0: print(n, "/", len(M), flush=True)
            time.sleep(0.6)
    print("done", flush=True)


main()
