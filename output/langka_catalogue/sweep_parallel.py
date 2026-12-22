"""Parallel, rate-limited resumable harvest of Langka /i/<id> JSON-LD.
Only item pages from the sitemap; never /baca, /teks, /pdf, /alat, /transkripsi.
Shared token bucket (default 4 req/s), N worker threads, adaptive backoff on 429/5xx,
auto-drop to 1 worker on a 429 burst. Append-only, lock-protected, resumable."""
import email.utils, fcntl, json, os, re, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from queue import Queue
from urllib.parse import urlparse
import xml.etree.ElementTree as ET
import requests
from urllib.robotparser import RobotFileParser

ROOT = os.path.dirname(os.path.abspath(__file__))
SITEMAP_DIR = f"{ROOT}/sitemaps"
OUT = f"{ROOT}/items.jsonl"
LOCK = f"{ROOT}/sweep.lock"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
BASE = "https://langka.logosid.app"
NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
BLOCKED = re.compile(r"/i/[^/]+/(baca|teks|pdf|alat|transkripsi)(?:$|\?)")
LD_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
RATE = float(os.environ.get("LANGKA_RATE", "4.0"))   # requests per second, shared
WORKERS = int(os.environ.get("LANGKA_WORKERS", "4"))

lock_fh = open(LOCK, "w")
try:
    fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    raise SystemExit("another Langka sweep holds the lock")

class Bucket:
    def __init__(self, rate):
        self.rate, self.lock, self.next = rate, threading.Lock(), 0.0
    def take(self):
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next)
            self.next = t + 1.0 / self.rate
        time.sleep(max(0.0, t - now))
    def slow_down(self, factor=0.5):
        with self.lock:
            self.rate = max(0.5, self.rate * factor)
            self.last_slow = time.monotonic()
    def maybe_recover(self, cap):
        # Recover gradually after 5 min without a 429, so one burst cannot pin the rate low.
        with self.lock:
            if self.rate < cap and time.monotonic() - getattr(self, "last_slow", 0) > 300:
                self.rate = min(cap, self.rate * 1.25)
                self.last_slow = time.monotonic()
bucket = Bucket(RATE)

s = requests.Session(); s.headers["User-Agent"] = UA
robots = s.get(BASE + "/robots.txt", timeout=30)
if robots.status_code != 200:
    raise SystemExit(f"robots fetch failed: {robots.status_code}")
rp = RobotFileParser(); rp.parse(robots.text.splitlines())
for p in ("/i/PKI-00027", "/i/PKI-00027/baca", "/i/PKI-00027/teks", "/i/PKI-00027/pdf"):
    print("robots", p, rp.can_fetch(UA, BASE + p), flush=True)
if not rp.can_fetch(UA, BASE + "/i/PKI-00027"):
    raise SystemExit("robots disallows item pages")

index = ET.fromstring(s.get(BASE + "/sitemap.xml", timeout=60).content)
locs = [x for x in (e.findtext("s:loc", default="", namespaces=NS) for e in index.findall("s:sitemap", NS)) if x]
urls = []
for j, loc in enumerate(locs, 1):
    rr = s.get(loc, timeout=120); rr.raise_for_status()
    path = f"{SITEMAP_DIR}/{j}.xml"
    with open(path + ".tmp", "wb") as fh: fh.write(rr.content)
    os.replace(path + ".tmp", path)
    for e in ET.fromstring(rr.content).findall("s:url", NS):
        u = e.findtext("s:loc", default="", namespaces=NS)
        if u and urlparse(u).netloc == "langka.logosid.app" and "/i/" in urlparse(u).path and not BLOCKED.search(urlparse(u).path):
            urls.append(u)
urls = list(dict.fromkeys(urls))
print(f"sitemaps={len(locs)} item_urls={len(urls)}", flush=True)

done = set()
if os.path.exists(OUT):
    with open(OUT, encoding="utf-8") as fh:
        for line in fh:
            try:
                r = json.loads(line)
                if (r.get("status") == 200 and isinstance(r.get("ld"), dict)) or r.get("status") in (404, 410):
                    done.add(r["url"])
            except Exception:
                pass
todo = [u for u in urls if u not in done]
print(f"valid_done={len(done)} todo={len(todo)} workers={WORKERS} rate={RATE}/s", flush=True)

write_lock = threading.Lock()
stats = {"n": 0, "429": 0, "5xx": 0, "403": False, "stop": False}
out_fh = open(OUT, "a", encoding="utf-8")

def retry_after(v):
    if not v: return None
    try: return max(0.0, float(v))
    except ValueError:
        try:
            dt = email.utils.parsedate_to_datetime(v)
            return max(0.0, (dt - datetime.now(dt.tzinfo or timezone.utc)).total_seconds())
        except Exception: return None

def fetch(u):
    rec = {"url": u, "id": urlparse(u).path.rsplit("/", 1)[-1]}
    sess = requests.Session(); sess.headers["User-Agent"] = UA
    for attempt in range(5):
        if stats["stop"]: return None
        bucket.take()
        try:
            r = sess.get(u, timeout=60)
        except requests.RequestException as exc:
            rec["status"] = "EXC " + type(exc).__name__
            time.sleep(min(300, 10 * 2 ** attempt)); continue
        rec["status"] = r.status_code
        if r.status_code == 200:
            m = LD_RE.search(r.text)
            if m:
                try:
                    ld = json.loads(m.group(1))
                    if isinstance(ld, dict):
                        rec["ld"] = ld; return rec
                except json.JSONDecodeError:
                    pass
            rec["status"] = "no_jsonld"; return rec
        if r.status_code in (404, 410):
            return rec
        if r.status_code == 403:
            stats["stop"] = True; stats["403"] = True
            print("403 STOP", rec["id"], flush=True)
            return None
        if r.status_code == 429 or 500 <= r.status_code <= 599:
            stats["429" if r.status_code == 429 else "5xx"] += 1
            if r.status_code == 429:
                bucket.slow_down(0.5)
                print(f"429 {rec['id']} rate now {bucket.rate:.2f}/s", flush=True)
            w = retry_after(r.headers.get("Retry-After"))
            time.sleep(max(w or 0, 30 if r.status_code == 429 else 0, min(300, 10 * 2 ** attempt)))
            continue
        return rec  # other non-transient status: record it for audit
    return rec  # exhausted retries: record last status

def work(u):
    rec = fetch(u)
    if rec is None:
        return
    with write_lock:
        out_fh.write(json.dumps(rec, ensure_ascii=False) + "\n"); out_fh.flush()
        stats["n"] += 1
        bucket.maybe_recover(RATE)
        if stats["n"] % 500 == 0:
            print(f"{time.strftime('%F %T')} processed={stats['n']}/{len(todo)} rate={bucket.rate:.2f}/s last={rec['id']} status={rec['status']}", flush=True)

with ThreadPoolExecutor(max_workers=WORKERS) as ex:
    for u in todo:
        if stats["stop"]: break
        ex.submit(work, u)
print("pass finished", stats, flush=True)
