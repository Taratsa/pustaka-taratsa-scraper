#!/usr/bin/env python3
"""Upload the embedded Langka-colonial PDFs to Taratsa. Serial, resumable, verify-by-book-page.

Order of operations per file (skill pustaka-taratsa-upload):
  1. skip if already logged 'uploaded'/'exists'
  2. /api/webhook/check (title+format only) -> exact+has_format => 'exists' (never upload)
     non-200 / 5xx => 'check_transient' (retryable), never treated as missing
  3. size gate (--max-mb, default 30): bigger => 'size_blocked' (retryable)
  4. POST /upload with a fresh session+CSRF; id comes from the response location
  5. verify on /book/<id>/ : pdf format present; record the title/authors/publisher/date/languages calibre stored
Nothing here deletes or edits existing books."""
import argparse, json, re, sys, time, html, fcntl
from pathlib import Path

sys.path.insert(0, "/home/xx/data/apps/agraria-upload")
import upload_agraria as u  # new_session, upload, BASE

ROOT = Path(__file__).parent / "output" / "langka_colonial"
LOG = ROOT / "upload_log.jsonl"

# Single-instance guard. Two overlapping runs each pass the dedupe check before
# either has logged its upload, and the same record lands on Taratsa twice.
_lock_fh = open(ROOT / "upload.lock", "w")
try:
    fcntl.flock(_lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    print("another upload_langka.py is already running; exiting", flush=True)
    raise SystemExit(0)


def logged():
    d = {}
    if LOG.exists():
        for l in open(LOG):
            r = json.loads(l); d[r["file"]] = r
    return d


def fold_title(x):
    import unicodedata
    x = (x or "").replace("\u2013", "-").replace("\u2014", "-").replace("\u2018", "'").replace("\u2019", "'")
    return unicodedata.normalize("NFKD", x).encode("ascii", "ignore").decode("ascii")


def embedded_path(m):
    n = Path(m["file"]).name
    n = n if n.lower().endswith(".pdf") else n + ".pdf"
    return ROOT / "embedded" / m["source"] / n


def check(s, title):
    for a in range(4):
        try:
            r = s.get(u.BASE + "/api/webhook/check", params={"title": title[:300], "format": "pdf"}, timeout=60)
        except Exception:
            time.sleep(5 * (a + 1)); continue
        if r.status_code in (429, 500, 502, 503, 504, 521, 522, 524):
            time.sleep(10 * (a + 1)); continue
        return r
    return None


def page_info(s, bid):
    r = s.get(f"{u.BASE}/book/{bid}/", timeout=40)
    t = r.text
    fm = sorted(set(re.findall(rf"/read/{bid}/(\w+)", t)))
    def pick(label):
        m = re.search(label + r"[^<]*</[^>]+>\s*<[^>]+>(.*?)</", t, re.S)
        return html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else None
    title = re.search(r"<title>(.*?)</title>", t, re.S)
    h = re.search(r"<h2[^>]*id=\"title\"[^>]*>(.*?)</h2>", t, re.S)
    return {"status": r.status_code, "formats": fm, "page_title": html.unescape(title.group(1)).strip() if title else None,
            "h2": html.unescape(re.sub(r"<[^>]+>", "", h.group(1))).strip() if h else None,
            "authors": sorted(set(html.unescape(x) for x in re.findall(r'href="/author/\d+[^"]*"[^>]*>(.*?)</a>', t, re.S))),
            "publishers": sorted(set(html.unescape(x).strip() for x in re.findall(r'href="/publisher/\d+[^"]*"[^>]*>(.*?)</a>', t, re.S))),
            "languages": sorted(set(re.findall(r'href="/language/\d+[^"]*"[^>]*>\s*([^<]+?)\s*<', t))),
            "pubdate": (re.search(r"Publishing date:\s*</?[^>]*>?\s*([^<]+)", t) or [None, None])[1]}


def main():
    # Single-instance lock: two runners over one manifest create duplicate books (happened 2026-11-24, 69 dupes).
    import fcntl
    lock_path = Path(__file__).parent / "output" / "langka_colonial" / ".upload.lock"
    lock_fh = open(lock_path, "w")
    try:
        fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("another upload_langka.py is already running (lock held): refusing to start")
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["commons", "marxists", "all"], default="all")
    ap.add_argument("--ids", default="", help="comma list of primary_id to limit to")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--max-mb", type=float, default=30)
    ap.add_argument("--pause", type=float, default=4.0)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    M = json.load(open(ROOT / "manifest.json"))
    ids = set(x for x in a.ids.split(",") if x)
    done = logged(); n = 0; ok = 0
    for m in M:
        if a.source != "all" and m["source"] != a.source: continue
        if ids and m["primary_id"] not in ids: continue
        if done.get(m["file"], {}).get("status") in ("uploaded", "exists"): continue
        if a.limit and n >= a.limit: break
        n += 1
        p = embedded_path(m); mb = p.stat().st_size / 1e6
        rec = {"file": m["file"], "primary_id": m["primary_id"], "source": m["source"], "title": m["title"], "mb": round(mb, 1), "ts": time.time()}
        if mb > a.max_mb:
            rec["status"] = "size_blocked"
        else:
            s, csrf = u.new_session()
            r = check(s, fold_title(m["title"]))
            if r is None or r.status_code != 200:
                rec.update(status="check_transient", http=getattr(r, "status_code", None))
            else:
                j = r.json(); res = j.get("results", [])
                hit = [b for b in res if b.get("exact_match") and b.get("has_format")]
                if hit:
                    rec.update(status="exists", book=hit[0].get("book_id"))
                elif a.dry_run:
                    rec["status"] = "would_upload"
                else:
                    try:
                        code, body = u.upload(s, csrf, p)
                    except Exception as e:
                        code, body = 0, type(e).__name__
                    loc = ""
                    try: loc = json.loads(body).get("location", "")
                    except Exception: pass
                    mm = re.search(r"/book/(\d+)", loc or "")
                    rec.update(http=code, location=loc)
                    if mm:
                        bid = mm.group(1); time.sleep(2)
                        info = page_info(s, bid); rec["book"] = bid; rec["page"] = info
                        rec["status"] = "uploaded" if "pdf" in info["formats"] else "unverified"
                        if rec["status"] == "uploaded": ok += 1
                    else:
                        rec["status"] = "failed"; rec["body"] = (body or "")[:160]
                time.sleep(a.pause)
        open(LOG, "a").write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(rec["status"], rec["source"], rec["primary_id"], rec.get("book", ""), rec["mb"], "MB", flush=True)
        if rec["status"] in ("failed", "unverified"):
            print("  STOP: needs a look ->", rec.get("body") or rec.get("page"), flush=True); break
    print("run done:", n, "attempted,", ok, "verified", flush=True)


main()
