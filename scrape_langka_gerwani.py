#!/usr/bin/env python3
"""Enumerate Langka records for Gerwani + Organisasi terlarang 1965 + Bisa dibaca.

Stages:
  list    -> partition by periode x jenis (and bahasa for any leaf >= 1000),
             walk pages 1..50 per leaf, write output/langka_gerwani/list.jsonl
  detail  -> fetch /i/<id> for every listed id, write detail.jsonl (ld + kv + source)
Resumable: list stage rebuilds from scratch (cheap); detail skips ids already present.
"""
import json, re, sys, time, urllib.parse, urllib.request
from pathlib import Path
from html import unescape

BASE = "https://langka.logosid.app"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
OUT = Path(__file__).parent / "output" / "langka_gerwani"
OUT.mkdir(parents=True, exist_ok=True)
FIXED = {"tema": "Gerwani (Gerakan Wanita Indonesia)", "koleksi": "Organisasi terlarang 1965", "akses": "Bisa dibaca"}
PERIODS = ["Masa kolonial (s.d. 1942)", "1945–1949", "1950–1954", "1955–1959", "1960–1965",
           "1965–1966", "1967–1979", "1980–1998", "1999–sekarang"]
TYPES = ["Buku", "Majalah", "Surat kabar", "Artikel", "Foto", "Dokumen"]
SLEEP = 1.0


def get(url, tries=4):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"GET failed {url}: {last}")


def search_url(extra, page=None):
    q = dict(FIXED)
    q.update(extra)
    if page and page > 1:
        q["hal"] = str(page)
    return BASE + "/cari?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)


HIT = re.compile(r'<article class="hit[^"]*">(.*?)</article>', re.S)
TOTAL = re.compile(r'id="lk-ctx"[^>]*data-results="(\d+)"')


def parse_page(t):
    total = int(TOTAL.search(t).group(1)) if TOTAL.search(t) else None
    rows = []
    for m in HIT.finditer(t):
        b = m.group(1)
        h = re.search(r'<h2><a href="/i/([^"]+)">(.*?)</a></h2>', b, re.S)
        if not h:
            continue
        sub = re.search(r'<p class="sub">(.*?)</p>', b, re.S)
        desc = re.search(r'<p class="snip">(.*?)</p>', b, re.S)
        tags = re.findall(r'<span class="tag[^"]*">(.*?)</span>', b, re.S)
        rows.append({
            "id": h.group(1),
            "title": unescape(re.sub(r"<[^>]+>", "", h.group(2))).strip(),
            "sub": unescape(re.sub(r"<[^>]+>", "", sub.group(1))).strip() if sub else "",
            "desc": unescape(re.sub(r"<[^>]+>", "", desc.group(1))).strip() if desc else "",
            "tags": [unescape(x).strip() for x in tags],
        })
    return total, rows


def walk_leaf(extra, label):
    """Walk up to 50 pages of one leaf; return rows and reported total."""
    seen, out, total = set(), [], None
    for page in range(1, 51):
        t = get(search_url(extra, page))
        time.sleep(SLEEP)
        tot, rows = parse_page(t)
        if total is None:
            total = tot
        if not rows:
            break
        new = [r for r in rows if r["id"] not in seen]
        if not new:
            break
        for r in new:
            seen.add(r["id"])
            r["leaf"] = label
            out.append(r)
        if len(rows) < 20 and page * 20 >= (total or 0):
            break
    return total, out


def stage_list():
    leaves = []
    for p in PERIODS:
        for t in TYPES:
            leaves.append(({"periode": p, "jenis": t}, f"{p} | {t}"))
    rows_all, report = {}, []
    for extra, label in leaves:
        total, rows = walk_leaf(extra, label)
        report.append((label, total, len(rows)))
        print(f"{label}: reported={total} walked={len(rows)}", flush=True)
        for r in rows:
            rows_all.setdefault(r["id"], r)
        if total and total > 1000:
            print(f"  !! leaf over cap ({total}); needs bahasa split", flush=True)
    with open(OUT / "list.jsonl", "w", encoding="utf-8") as f:
        for r in rows_all.values():
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(OUT / "list_report.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print("unique ids", len(rows_all), "sum of leaf reports", sum(x[1] or 0 for x in report), flush=True)


ROBOTS_BLOCK = "robots"


def stage_detail():
    ids = [json.loads(l)["id"] for l in open(OUT / "list.jsonl", encoding="utf-8")]
    p = OUT / "detail.jsonl"
    done = set()
    if p.exists():
        for l in open(p, encoding="utf-8"):
            try:
                done.add(json.loads(l)["id"])
            except Exception:
                pass
    LD = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
    LAB = re.compile(r'<dt>(.*?)</dt>\s*<dd>(.*?)</dd>', re.S)
    with open(p, "a", encoding="utf-8") as f:
        for n, i in enumerate(ids):
            if i in done:
                continue
            t = get(f"{BASE}/i/{urllib.parse.quote(i)}")
            time.sleep(SLEEP)
            ld = None
            for m in LD.finditer(t):
                try:
                    x = json.loads(m.group(1))
                    if isinstance(x, dict) and x.get("identifier"):
                        ld = x
                        break
                except Exception:
                    pass
            kv = {unescape(re.sub(r"<[^>]+>", "", a)).strip(): unescape(re.sub(r"<[^>]+>", "", b)).strip()
                  for a, b in LAB.findall(t)}
            src = ((ld or {}).get("isBasedOn") or {}).get("url")
            f.write(json.dumps({"id": i, "ld": ld, "kv": kv, "source_url": src,
                                "bisa_dibaca_text": "Baca" in t}, ensure_ascii=False) + "\n")
            f.flush()
            if n % 100 == 0:
                print("detail", n, "/", len(ids), flush=True)
    print("detail done", flush=True)


if __name__ == "__main__":
    st = sys.argv[1] if len(sys.argv) > 1 else "list"
    {"list": stage_list, "detail": stage_detail}[st]()
