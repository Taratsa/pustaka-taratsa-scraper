#!/usr/bin/env python3
"""Fetch original files + source-side metadata for Langka colonial records.

Sources (user-approved 2026-11-24): marxists.org (crawl-delay 1s), commons.wikimedia.org (5s).
Only /wiki/File:... pages and upload.wikimedia.org file URLs are used on Commons
(/w/ and /api/ are disallowed in its robots.txt). Resumable; verifies %PDF magic + size.
"""
import argparse, hashlib, html, json, re, threading, time, urllib.parse, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parent / "output" / "langka_colonial"
OUT = ROOT / "originals"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
DELAY = {"marxists": 1.2, "commons": 5.2}


def req(url, method="GET", tries=3):
    for i in range(tries):
        try:
            r = urllib.request.Request(url, method=method, headers={"User-Agent": UA})
            with urllib.request.urlopen(r, timeout=120) as f:
                h = {k.lower(): v for k, v in f.headers.items()}
                return f.status, h, (f.read() if method == "GET" else b"")
        except urllib.error.HTTPError as e:
            if e.code in (429, 503):
                ra = e.headers.get("Retry-After") if e.headers else None
                wait = min(int(ra), 300) if ra and ra.isdigit() else 60 * (i + 1)
                print(f"  {e.code} on {url[-60:]} -> wait {wait}s", flush=True)
                time.sleep(wait); continue
            return e.code, {}, b""
        except Exception as e:
            print(f"  ERR {type(e).__name__} {e}", flush=True); time.sleep(5 * (i + 1))
    return 0, {}, b""


def done(p):
    s = set()
    if p.exists():
        for l in p.open():
            try: s.add(json.loads(l)["url"])
            except Exception: pass
    return s


def safe(name):
    return re.sub(r"[^\w.\- ]+", "_", urllib.parse.unquote(name)).strip()[:150]


def save(url, dest):
    st, h, body = req(url)
    ok = st == 200 and len(body) > 0
    magic = body[:5]
    rec = {"status": st, "bytes": len(body), "content_type": h.get("content-type"),
           "magic_pdf": magic == b"%PDF-", "sha256": hashlib.sha256(body).hexdigest() if ok else None}
    cl = h.get("content-length")
    rec["size_matches_header"] = (int(cl) == len(body)) if cl else None
    if ok:
        dest.parent.mkdir(parents=True, exist_ok=True); dest.write_bytes(body)
        rec["path"] = str(dest.relative_to(ROOT))
    return rec


def run_marxists(urls):
    lp = OUT / "marxists.jsonl"; seen = done(lp)
    with lp.open("a") as f:
        for u in urls:
            if u in seen: continue
            enc = urllib.parse.quote(u, safe=":/%")
            rec = {"url": u, "source": "marxists.org"}
            ext = u.rsplit(".", 1)[-1].lower()
            rec.update(save(enc, OUT / "marxists" / safe(u.split("/")[-1])))
            if rec.get("path") and ext in ("htm", "html"):
                rec["magic_pdf"] = None
            f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
            print("marxists", rec["status"], rec["bytes"], u.split("/")[-1], flush=True)
            time.sleep(DELAY["marxists"])


def strip(t):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t or ""))).strip()


def parse_commons(t):
    d = {}
    m = re.search(r'<a[^>]+href="(https://upload\.wikimedia\.org/wikipedia/commons/[^"]+)"[^>]*class="internal"', t) \
        or re.search(r'class="fullMedia".*?<a href="([^"]+)"', t, re.S)
    d["file_url"] = html.unescape(m.group(1)) if m else None
    m = re.search(r'<td id="fileinfotpl_desc"[^>]*>.*?<td>(.*?)</td>', t, re.S)
    d["description"] = strip(m.group(1)) if m else None
    for key, label in (("author", "fileinfotpl_aut"), ("date", "fileinfotpl_date"),
                       ("source", "fileinfotpl_src"), ("permission", "fileinfotpl_perm")):
        m = re.search(r'id="%s"[^>]*>.*?<td[^>]*>(.*?)</td>' % label, t, re.S)
        d[key] = strip(m.group(1)) if m else None
    d["licence"] = sorted({strip(x) for x in re.findall(r'<span class="licensetpl_short">(.*?)</span>', t)})
    m = re.search(r"([\d,]+)\s*pages?", t); d["pages"] = int(m.group(1).replace(",", "")) if m else None
    m = re.search(r"File size:\s*([^<(]+)", t); d["file_size_text"] = strip(m.group(1)) if m else None
    m = re.search(r"<title>(.*?)</title>", t, re.S); d["title"] = strip(m.group(1)) if m else None
    d["categories"] = sorted(set(re.findall(r'href="/wiki/Category:([^"#]+)"', t)))[:15]
    return d


def run_commons(urls, download, max_mb):
    lp = OUT / "commons.jsonl"; seen = done(lp)
    with lp.open("a") as f:
        for u in urls:
            if u in seen: continue
            rec = {"url": u, "source": "commons.wikimedia.org"}
            st, _, body = req(u); rec["page_status"] = st
            time.sleep(DELAY["commons"])
            if st == 200:
                pc = parse_commons(body.decode("utf8", "replace")); pc["source_credit"] = pc.pop("source"); rec.update(pc)
                fu = rec.get("file_url")
                if download and fu:
                    st2, h, _ = req(fu, method="HEAD"); time.sleep(1)
                    size = int(h.get("content-length") or 0); rec["head_bytes"] = size
                    if size and size > max_mb * 1e6:
                        rec["download"] = "skipped_over_cap"
                    else:
                        r2 = save(fu, OUT / "commons" / safe(u.split("File:")[-1]))
                        rec["download"] = r2
                        time.sleep(DELAY["commons"])
            f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
            print("commons", st, (rec.get("download") or {}).get("bytes") if isinstance(rec.get("download"), dict) else rec.get("download"), u.split("File:")[-1][:70], flush=True)


class Bucket:
    """Shared token bucket so total download speed stays under the Wikimedia media-API cap (25 Mbps)."""
    def __init__(self, bytes_per_s):
        self.rate = bytes_per_s; self.t = time.time(); self.allow = bytes_per_s; self.lock = threading.Lock()

    def take(self, n):
        while True:
            with self.lock:
                now = time.time(); self.allow = min(self.rate, self.allow + (now - self.t) * self.rate); self.t = now
                if self.allow >= n:
                    self.allow -= n; return
                need = (n - self.allow) / self.rate
            time.sleep(min(need, 1))


def save_stream(url, dest, bucket, tries=3):
    last = {"status": 0, "bytes": 0}
    for i in range(tries):
        try:
            r = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(r, timeout=120) as f:
                h = {k.lower(): v for k, v in f.headers.items()}
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(dest.name + ".part"); sha = hashlib.sha256(); n = 0; first = b""
                with tmp.open("wb") as o:
                    while True:
                        b = f.read(65536)
                        if not b: break
                        bucket.take(len(b)); o.write(b); sha.update(b); n += len(b)
                        if not first: first = b[:5]
            cl = h.get("content-length")
            if cl and int(cl) != n:
                raise IOError(f"short read {n}/{cl}")
            tmp.replace(dest)
            return {"status": 200, "bytes": n, "content_type": h.get("content-type"), "magic_pdf": first == b"%PDF-",
                    "sha256": sha.hexdigest(), "size_matches_header": (int(cl) == n) if cl else None,
                    "path": str(dest.relative_to(ROOT))}
        except urllib.error.HTTPError as e:
            last = {"status": e.code, "bytes": 0}
            if e.code in (429, 503):
                ra = e.headers.get("Retry-After") if e.headers else None
                wait = min(int(ra), 300) if ra and ra.isdigit() else 60 * (i + 1)
                print(f"  {e.code} -> wait {wait}s", flush=True); time.sleep(wait); continue
            return last
        except Exception as e:
            last = {"status": 0, "bytes": 0, "error": f"{type(e).__name__}: {e}"}
            print(f"  ERR {type(e).__name__} {e}", flush=True); time.sleep(5 * (i + 1))
    return last


def run_commons_parallel(urls, max_mb, workers, delay, mbps):
    lp = OUT / "commons.jsonl"; seen = done(lp); lock = threading.Lock()
    bucket = Bucket(mbps * 1e6 / 8); todo = [u for u in urls if u not in seen]
    print(f"commons todo={len(todo)} workers={workers} delay={delay}s cap={mbps}Mbps", flush=True)
    t0 = time.time(); stat = {"n": 0, "bytes": 0}

    def work(u):
        rec = {"url": u, "source": "commons.wikimedia.org"}
        st, _, body = req(u); rec["page_status"] = st; time.sleep(delay)
        if st == 200:
            pc = parse_commons(body.decode("utf8", "replace")); pc["source_credit"] = pc.pop("source"); rec.update(pc)
            fu = rec.get("file_url")
            if fu:
                st2, h, _ = req(fu, method="HEAD"); time.sleep(delay)
                size = int(h.get("content-length") or 0); rec["head_bytes"] = size
                if size and size > max_mb * 1e6: rec["download"] = "skipped_over_cap"
                else: rec["download"] = save_stream(fu, OUT / "commons" / safe(u.split("File:")[-1]), bucket)
        with lock:
            open(lp, "a").write(json.dumps(rec, ensure_ascii=False) + "\n")
            d = rec.get("download"); b = d.get("bytes", 0) if isinstance(d, dict) else 0
            stat["n"] += 1; stat["bytes"] += b
            el = time.time() - t0
            print(f"commons {rec['page_status']} {b} {u.split('File:')[-1][:60]} | {stat['n']}/{len(todo)} avg {stat['bytes']/1e6/max(el,1)*8:.1f} Mbps", flush=True)
        time.sleep(delay)

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(work, todo))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("which", choices=["marxists", "commons"])
    ap.add_argument("--no-download", action="store_true")
    ap.add_argument("--max-mb", type=float, default=300)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--delay", type=float, default=0)
    ap.add_argument("--mbps", type=float, default=20)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    T = json.load(open(ROOT / "targets.json"))
    urls = T[a.which][: a.limit or None]
    if a.which == "marxists": run_marxists(urls)
    elif a.workers > 1 or a.delay: run_commons_parallel(urls, a.max_mb, min(a.workers, 2), a.delay or 1.0, a.mbps)
    else: run_commons(urls, not a.no_download, a.max_mb)
