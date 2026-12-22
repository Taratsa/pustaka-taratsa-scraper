"""Build a local Pustaka title index from OPDS /opds/new (30 per page), then store
normalised titles + book ids. Read-only, polite (1 req/s), resumable."""
import json, os, time, re, unicodedata
import requests
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = f"{ROOT}/pustaka_index.jsonl"
NS = {"a": "http://www.w3.org/2005/Atom", "d": "http://purl.org/dc/terms/"}
s = requests.Session(); s.headers["User-Agent"] = "Hermes-Upload/1.0"

done = set()
if os.path.exists(OUT):
    done = {json.loads(l)["offset"] for l in open(OUT, encoding="utf-8")}
empty_run = 0
off = 0
with open(OUT, "a", encoding="utf-8") as fh:
    while True:
        if off in done:
            off += 30; continue
        r = s.get("https://pustaka.taratsa.id/opds/new", params={"offset": off}, timeout=90)
        if r.status_code != 200:
            time.sleep(10); continue
        entries = ET.fromstring(r.content).findall("a:entry", NS)
        rows = []
        for e in entries:
            links = [h for h in (l.get("href") or "" for l in e.findall("a:link", NS)) if h.startswith("/opds/download/")]
            bid = None
            for h in links:
                m = re.search(r"/opds/download/(\d+)/", h)
                if m: bid = m.group(1); break
            rows.append({"book_id": bid,
                         "title": e.findtext("a:title", default="", namespaces=NS),
                         "author": e.findtext("a:author/a:name", default="", namespaces=NS),
                         "formats": sorted({h.rstrip("/").rsplit("/", 1)[-1] for h in links})})
        fh.write(json.dumps({"offset": off, "entries": rows}, ensure_ascii=False) + "\n"); fh.flush()
        empty_run = empty_run + 1 if not entries else 0
        if empty_run >= 2:
            break
        off += 30
        time.sleep(1.0)
print("pages done up to offset", off)
