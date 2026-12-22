"""Resumable harvest of Langka's public item-page JSON-LD from its sitemap.
Only /i/<id> pages; never /baca, /teks, /pdf, /alat, /transkripsi.
One request/second plus explicit Retry-After/exponential backoff.
"""
import email.utils
import fcntl
import json
import os
import re
import time
import requests
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
SITEMAP_DIR = f"{ROOT}/sitemaps"
OUT = f"{ROOT}/items.jsonl"
LOCK = f"{ROOT}/sweep.lock"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
BASE = "https://langka.logosid.app"
NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
BLOCKED = re.compile(r"/i/[^/]+/(baca|teks|pdf|alat|transkripsi)(?:$|\?)")
LD_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
os.makedirs(SITEMAP_DIR, exist_ok=True)

lock_fh = open(LOCK, "w")
try:
    fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    raise SystemExit("another Langka sweep holds the lock")

s = requests.Session()
s.headers["User-Agent"] = UA
robots = s.get(BASE + "/robots.txt", timeout=30)
if robots.status_code != 200:
    raise SystemExit(f"robots fetch failed: {robots.status_code}")
from urllib.robotparser import RobotFileParser
rp = RobotFileParser()
rp.parse(robots.text.splitlines())
for path in ("/i/PKI-00027", "/i/PKI-00027/baca", "/i/PKI-00027/teks", "/i/PKI-00027/pdf"):
    print("robots", path, rp.can_fetch(UA, BASE + path), flush=True)
if not rp.can_fetch(UA, BASE + "/i/PKI-00027"):
    raise SystemExit("robots disallows item pages")

# Refresh and validate the public sitemap index and all child sitemaps.
root_resp = s.get(BASE + "/sitemap.xml", timeout=60)
root_resp.raise_for_status()
index = ET.fromstring(root_resp.content)
locs = [e.findtext("s:loc", default="", namespaces=NS)
        for e in index.findall("s:sitemap", NS)]
locs = [x for x in locs if x]
urls = []
for j, loc in enumerate(locs, 1):
    rr = s.get(loc, timeout=120)
    rr.raise_for_status()
    path = f"{SITEMAP_DIR}/{j}.xml"
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(rr.content)
    os.replace(tmp, path)
    tree = ET.fromstring(rr.content)
    for e in tree.findall("s:url", NS):
        u = e.findtext("s:loc", default="", namespaces=NS)
        if (u and urlparse(u).netloc == "langka.logosid.app"
                and "/i/" in urlparse(u).path
                and not BLOCKED.search(urlparse(u).path)):
            urls.append(u)
urls = list(dict.fromkeys(urls))
print(f"sitemaps={len(locs)} item_urls={len(urls)}", flush=True)

# Only valid JSON-LD (or a confirmed permanent 404/410/no_jsonld outcome) counts as done.
done = set()
if os.path.exists(OUT):
    with open(OUT, encoding="utf-8") as fh:
        for line in fh:
            try:
                r = json.loads(line)
                if r.get("status") == 200 and isinstance(r.get("ld"), dict):
                    done.add(r["url"])
                if r.get("status") in (404, 410, "no_jsonld"):
                    done.add(r["url"])
            except Exception:
                pass
todo = [u for u in urls if u not in done]
print(f"valid_done={len(done)} todo={len(todo)}", flush=True)


def retry_after_seconds(value):
    if not value:
        return None
    try:
        return max(0, float(value))
    except ValueError:
        try:
            dt = email.utils.parsedate_to_datetime(value)
            return max(0, (dt - datetime.now(dt.tzinfo or timezone.utc)).total_seconds())
        except Exception:
            return None

consecutive_failures = 0
with open(OUT, "a", encoding="utf-8") as fh:
    for n, u in enumerate(todo, 1):
        rec = {"url": u, "id": urlparse(u).path.rsplit("/", 1)[-1]}
        final = False
        for attempt in range(5):
            try:
                r = s.get(u, timeout=60)
                rec["status"] = r.status_code
                if r.status_code == 403:
                    print("403 STOP; no retry or UA change", flush=True)
                    final = True
                    break
                if r.status_code == 200:
                    m = LD_RE.search(r.text)
                    if m:
                        try:
                            ld = json.loads(m.group(1))
                            if isinstance(ld, dict):
                                rec["ld"] = ld
                                final = True
                                consecutive_failures = 0
                                break
                        except json.JSONDecodeError:
                            pass
                    if attempt < 2:
                        wait = 5 * (attempt + 1)
                        print(f"no JSON-LD {rec['id']} retry in {wait}s", flush=True)
                        time.sleep(wait)
                        continue
                    rec["status"] = "no_jsonld"
                    final = True
                    consecutive_failures += 1
                    break
                if r.status_code in (404, 410):
                    final = True
                    consecutive_failures += 1
                    break
                if r.status_code == 429 or 500 <= r.status_code <= 599:
                    wait = retry_after_seconds(r.headers.get("Retry-After"))
                    if wait is None:
                        wait = min(300, 10 * (2 ** attempt))
                    if r.status_code == 429:
                        wait = max(30.0, wait)
                    print(f"HTTP {r.status_code} {rec['id']} retry {attempt+1}/5 in {wait:.1f}s", flush=True)
                    time.sleep(wait)
                    continue
                # Non-transient response: record it for audit and stop retrying it this pass.
                final = True
                consecutive_failures += 1
                break
            except requests.RequestException as exc:
                rec["status"] = "EXC " + type(exc).__name__
                if attempt < 4:
                    wait = min(300, 10 * (2 ** attempt))
                    print(f"request exception {rec['id']} retry {attempt+1}/5 in {wait}s: {type(exc).__name__}", flush=True)
                    time.sleep(wait)
                    continue
                consecutive_failures += 1
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        fh.flush()
        if n % 100 == 0:
            print(f"{time.strftime('%F %T')} processed={n}/{len(todo)} valid_done={len(done)} last={rec['id']} status={rec['status']}", flush=True)
        if rec.get("status") == 403:
            break
        if consecutive_failures >= 25:
            print("25 consecutive unresolved/non-200 pages; stopping for review", flush=True)
            break
        # Honor a minimum of one second between normal page requests.
        time.sleep(1.0)
print("pass finished", flush=True)
