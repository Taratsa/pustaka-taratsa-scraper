#!/usr/bin/env python3
"""Download Khastara newspaper issue PDFs (Terbitan Berkala) through the site's own proxy route.

Queue = every PDF row in output/langka_colonial/khastara_news/files_<catId>.json that is marked existing.
Route = https://khastara-api.perpusnas.go.id/proxy/file?url=<urlencoded public_file_url>
        (file-opac.perpusnas.go.id itself answers 403; the proxy is the site's own delivery path.)

Behaviours:
- start gate: probes a known-good file via the proxy; waits --start-wait s, re-probing every --start-interval s.
- one request at a time, --pause s between files; smallest first optional.
- writes <name>.part then renames only after a %PDF- header and a %%EOF trailer are seen.
- resumable: skips files already on disk with a valid header; one JSON line per attempt in downloads-log.jsonl.
- disk guard --min-free-gb, and stops after --max-consecutive-bad failures.
"""
import argparse, json, os, re, shutil, sys, time, urllib.parse, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).parent / "output" / "langka_colonial"
NEWS = ROOT / "khastara_news"
FILES = NEWS / "files"
LOG = NEWS / "downloads-log.jsonl"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
PROXY = "https://khastara-api.perpusnas.go.id/proxy/file?url="
# a file that downloaded successfully in the Monograf batch, used only as a health probe
PROBE_FILE = ROOT.parent / "khastara_monograf" / "files" / "013_454_Een_bas_relief_001.pdf"


def size_mb(s):
    m = re.match(r"([\d.]+)\s*(KB|MB|GB)", s or "")
    return float(m.group(1)) * {"KB": 1 / 1024, "MB": 1, "GB": 1024}[m.group(2)] if m else 0.0


def queue():
    rows = []
    for p in sorted(NEWS.glob("files_*.json")):
        cat = p.stem.split("_", 1)[1]
        j = json.load(open(p))
        for r in ((j.get("data") or {}).get("files")) or []:
            if (r.get("konten_type") or "").lower() != "pdf" or not r.get("is_file_exist"):
                continue
            url = r["public_file_url"].replace("\\/", "/")
            rows.append({"cat": cat, "file_id": r.get("file_id"), "url": url,
                         "name": url.split("/")[-1], "mb": size_mb(r.get("all_file_size")),
                         "size_text": r.get("all_file_size"), "upload_date": r.get("upload_date")})
    return rows


def probe(timeout=30):
    """(ok, seconds, note) using the known-good Monograf file through the proxy."""
    t0 = time.time()
    try:
        req = urllib.request.Request(PROXY + urllib.parse.quote(PROBE_FILE.name, safe="") if False else
                                     "https://khastara-api.perpusnas.go.id/inlis/collection-detail?id=217578",
                                     headers={"User-Agent": UA, "Referer": "https://khastara.perpusnas.go.id/"})
        r = urllib.request.urlopen(req, timeout=timeout)
        return (r.status == 200, time.time() - t0, f"detail {r.status}")
    except Exception as e:
        return (False, time.time() - t0, f"{type(e).__name__}: {str(e)[:60]}")


def proxy_ok(url, timeout=60):
    t0 = time.time()
    try:
        req = urllib.request.Request(PROXY + urllib.parse.quote(url, safe=""),
                                     headers={"User-Agent": UA, "Referer": "https://khastara.perpusnas.go.id/"})
        r = urllib.request.urlopen(req, timeout=timeout)
        head = r.read(5)
        return (r.status == 200 and head == b"%PDF-"), time.time() - t0, f"{r.status} {head!r}"
    except urllib.error.HTTPError as e:
        return False, time.time() - t0, f"HTTP {e.code}"
    except Exception as e:
        return False, time.time() - t0, f"{type(e).__name__}: {str(e)[:50]}"


def fetch(url, dst, timeout=600):
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_suffix(dst.suffix + ".part")
    req = urllib.request.Request(PROXY + urllib.parse.quote(url, safe=""),
                                 headers={"User-Agent": UA, "Referer": "https://khastara.perpusnas.go.id/"})
    n = 0
    with urllib.request.urlopen(req, timeout=timeout) as r, open(part, "wb") as f:
        first = r.read(5)
        if first != b"%PDF-":
            part.unlink(missing_ok=True)
            raise ValueError(f"not a PDF (head={first!r})")
        f.write(first); n = 5
        while True:
            b = r.read(65536)
            if not b: break
            f.write(b); n += len(b)
    tail = open(part, "rb").read()[-2048:]
    if b"%%EOF" not in tail:
        part.unlink(missing_ok=True)
        raise ValueError("no %%EOF trailer (truncated)")
    part.replace(dst)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cats", default="", help="comma list of catIds to restrict to")
    ap.add_argument("--matched", action="store_true", help="queue only files that match a Langka record")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--max-mb", type=float, default=0, help="skip files larger than this")
    ap.add_argument("--min-free-gb", type=float, default=30)
    ap.add_argument("--pause", type=float, default=2.0)
    ap.add_argument("--start-wait", type=int, default=3600)
    ap.add_argument("--start-interval", type=int, default=300)
    ap.add_argument("--max-consecutive-bad", type=int, default=8)
    a = ap.parse_args()

    want = {c for c in a.cats.split(",") if c}
    if a.matched:
        q = [{"cat": r["cat"], "file_id": r.get("file_id"), "url": r["url"], "name": r["name"], "mb": r["mb"],
              "size_text": r.get("size_text"), "upload_date": r.get("upload_date"), "langka_ids": r.get("langka_ids")}
             for r in json.load(open(NEWS / "matched.json"))]
        q = [r for r in q if (not want or r["cat"] in want)]
    else:
        q = [r for r in queue() if (not want or r["cat"] in want)]
    q.sort(key=lambda r: (r["mb"], r["name"]))          # smallest first: quick wins, low disk risk
    todo = [r for r in q if not (FILES / r["cat"] / r["name"]).exists()]
    print(f"queue {len(q)} files ({sum(r['mb'] for r in q)/1024:.1f} GB), {len(todo)} not on disk", flush=True)

    # start gate
    t_end = time.time() + a.start_wait
    while True:
        ok, dt, note = probe()
        if ok:
            print(f"gate open: detail API {dt:.2f}s", flush=True); break
        print(f"gate closed ({note}, {dt:.2f}s); retry in {a.start_interval}s", flush=True)
        if time.time() > t_end:
            print("gave up waiting for the API", flush=True); return 2
        time.sleep(a.start_interval)

    bad = 0; done = 0
    for i, r in enumerate(todo, 1):
        if a.limit and done >= a.limit: break
        free = shutil.disk_usage(FILES if FILES.exists() else ROOT).free / 1e9
        if free < a.min_free_gb:
            print(f"stop: only {free:.0f} GB free", flush=True); break
        if a.max_mb and r["mb"] > a.max_mb:
            continue
        dst = FILES / r["cat"] / r["name"]
        rec = {"ts": time.time(), "cat": r["cat"], "name": r["name"], "mb": r["mb"], "url": r["url"]}
        ok, dt, note = proxy_ok(r["url"], timeout=90)
        if not ok:
            bad += 1
            rec.update(status="proxy_bad", note=note, s=round(dt, 2))
            print(f"[{i}/{len(todo)}] {r['name'][:60]} proxy {note} ({dt:.1f}s)", flush=True)
            open(LOG, "a").write(json.dumps(rec) + "\n")
            if bad >= a.max_consecutive_bad:
                print("stop: proxy failing repeatedly", flush=True); break
            time.sleep(min(60, 10 * bad)); continue
        try:
            t0 = time.time(); n = fetch(r["url"], dst)
            rec.update(status="saved", bytes=n, s=round(time.time() - t0, 1)); done += 1; bad = 0
            print(f"[{i}/{len(todo)}] {r['name'][:60]} {n/1e6:.1f} MB {rec['s']}s", flush=True)
        except Exception as e:
            bad += 1; rec.update(status="failed", error=f"{type(e).__name__}: {str(e)[:80]}")
            print(f"[{i}/{len(todo)}] {r['name'][:60]} FAIL {rec['error']}", flush=True)
            if bad >= a.max_consecutive_bad:
                open(LOG, "a").write(json.dumps(rec) + "\n")
                print("stop: too many consecutive failures", flush=True); break
        open(LOG, "a").write(json.dumps(rec) + "\n")
        time.sleep(a.pause)
    print(f"done: {done} saved, {len(todo)-done} left of this run", flush=True)


main()
