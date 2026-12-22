#!/usr/bin/env python3
"""Langka (langka.logosid.app) colonial-period filter -> original-source resolver.

Stage 1  list   : walk /cari?periode=...&hal=N, collect id/title/date/type/tags -> list.jsonl
Stage 2  detail : fetch /i/<id>, read JSON-LD (isBasedOn = original source) -> detail.jsonl
Both stages are resumable (append-only jsonl, skip done ids), identified UA, ~1 req/s.
"""
from urllib.parse import quote_plus
import argparse, html, json, re, time, urllib.request, urllib.error
from pathlib import Path

BASE = "https://langka.logosid.app"
PERIODE = "Masa+kolonial+%28s.d.+1942%29"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
OUT = Path(__file__).parent / "output" / "langka_colonial"


def get(url, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.status, r.read().decode("utf8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in (429, 503, 403):
                time.sleep(15 * (i + 1)); continue
            return e.code, ""
        except Exception:
            time.sleep(5 * (i + 1))
    return 0, ""


HIT = re.compile(r'<article class="hit[^"]*">(.*?)</article>', re.S)


def parse_list(t):
    rows = []
    for a in HIT.findall(t):
        m = re.search(r'<h2><a href="/i/([^"]+)">(.*?)</a></h2>', a, re.S)
        if not m:
            continue
        sub = re.search(r'<p class="sub">(.*?)</p>', a, re.S)
        tags = re.findall(r'<span class="tag[^"]*">(.*?)</span>', a)
        desc = re.search(r'<p class="(?:snip|desc|sum)[^"]*">(.*?)</p>', a, re.S)
        rows.append({"id": m.group(1), "title": html.unescape(m.group(2)),
                     "sub": html.unescape(sub.group(1)) if sub else None,
                     "tags": [html.unescape(x) for x in tags],
                     "desc": html.unescape(re.sub("<[^>]+>", "", desc.group(1))) if desc else None})
    return rows


def done_ids(p):
    s = set()
    if p.exists():
        for l in p.open():
            try: s.add(json.loads(l)["id"])
            except Exception: pass
    return s


def stage_list(sleep, order):
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / "list.jsonl"; state = OUT / "list.state"
    seen = done_ids(p)
    start = int(state.read_text()) if state.exists() else 1
    qs = f"&urut={order}" if order else ""
    st, t = get(f"{BASE}/cari?periode={PERIODE}{qs}")
    total = int(re.search(r"([\d.]+) hasil", t).group(1).replace(".", ""))
    per = len(parse_list(t)); pages = -(-total // per)
    print(f"total={total} per_page={per} pages={pages} resume_at={start}", flush=True)
    with p.open("a") as f:
        for n in range(start, pages + 1):
            st, t = get(f"{BASE}/cari?periode={PERIODE}{qs}&hal={n}")
            rows = parse_list(t)
            if st != 200 or not rows:
                print(f"page {n} status={st} rows={len(rows)} -> stop", flush=True); return
            for r in rows:
                if r["id"] not in seen:
                    seen.add(r["id"]); r["page"] = n; f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush(); state.write_text(str(n + 1))
            if n % 20 == 0: print(f"page {n}/{pages} unique={len(seen)}", flush=True)
            time.sleep(sleep)
    print("list done unique=", len(seen), "expected", total, flush=True)


def stage_detail(sleep):
    lp = OUT / "list.jsonl"; dp = OUT / "detail.jsonl"
    have = done_ids(dp)
    ids = [json.loads(l)["id"] for l in lp.open()]
    todo = [i for i in ids if i not in have]
    print(f"detail todo={len(todo)} of {len(ids)}", flush=True)
    keys = ("Jenis", "Tanggal", "Terbitan", "Halaman", "Bahasa", "Koleksi", "Teks", "Sumber", "ID", "Lisensi")
    with dp.open("a") as f:
        for k, i in enumerate(todo, 1):
            st, t = get(f"{BASE}/i/{i}")
            rec = {"id": i, "status": st}
            m = re.search(r'<script type="application/ld\+json">(.*?)</script>', t, re.S)
            if m:
                try:
                    j = json.loads(m.group(1)); rec["ld"] = j
                    rec["source_url"] = (j.get("isBasedOn") or {}).get("url")
                    rec["source_name"] = (j.get("isBasedOn") or {}).get("name")
                except Exception: pass
            body = re.sub(r"<script.*?</script>|<style.*?</style>", "", t, flags=re.S)
            body = html.unescape(re.sub(r"<[^>]+>", "\n", body))
            lines = [x.strip() for x in body.split("\n") if x.strip()]
            kv = {}
            for a, b in zip(lines, lines[1:]):
                if a in keys: kv.setdefault(a, b)
            rec["kv"] = kv
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if k % 100 == 0: f.flush(); print(f"detail {k}/{len(todo)}", flush=True)
            time.sleep(sleep)


FACETS = ["jenis", "koleksi", "bahasa", "tema", "terbitan"]
CAP = 1000  # langka stops serving results after page 50 (20/page)


def count_of(t):
    m = re.search(r"([\d.]+) hasil", t)
    return int(m.group(1).replace(".", "")) if m else 0


def facet_values(t, base, key):
    from urllib.parse import parse_qsl
    cur = dict(parse_qsl(base))
    vals = []
    for h in re.findall(r'href="(/cari\?[^"]+)"', t):
        d = dict(parse_qsl(html.unescape(h).split("?", 1)[1]))
        if key in d and key not in cur and {k: v for k, v in d.items() if k != key} == cur:
            vals.append(d[key])
    return sorted(set(vals))


def stage_list2(sleep):
    """Recursive partition so every slice is <= CAP results; dedupe by id; log slices that cannot be split."""
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / "list.jsonl"; gaps = OUT / "list_gaps.jsonl"; doneq = OUT / "list_done_queries.txt"
    seen = done_ids(p)
    finished = set(doneq.read_text().splitlines()) if doneq.exists() else set()
    f = p.open("a"); dq = doneq.open("a")
    base = "periode=" + PERIODE

    def walk(q, order, n):
        qs = f"&urut={order}" if order else ""
        pages = -(-min(n, CAP) // 20)
        for pg in range(1, pages + 1):
            st, t = get(f"{BASE}/cari?{q}{qs}&hal={pg}")
            rows = parse_list(t)
            for attempt in range(5):
                if st == 200 and rows: break
                print(f"  retry {attempt+1} page {pg} st={st} [{q}]", flush=True); time.sleep(20 * (attempt + 1))
                st, t = get(f"{BASE}/cari?{q}{qs}&hal={pg}"); rows = parse_list(t)
            if st != 200 or not rows:
                f.flush(); raise RuntimeError(f"walk failed page {pg} st={st} [{q}]")
            for r in rows:
                if r["id"] not in seen:
                    seen.add(r["id"]); r["q"] = q; f.write(json.dumps(r, ensure_ascii=False) + "\n")
            time.sleep(sleep)
        f.flush()

    def go(q):
        if q in finished: return
        st, t = get(f"{BASE}/cari?{q}"); time.sleep(sleep)
        n = count_of(t)
        if n == 0:
            pass
        elif n <= CAP:
            walk(q, "", n)
        else:
            used = set(re.findall(r"(?:^|&)(\w+)=", q))
            for key in FACETS:
                if key in used: continue
                vals = facet_values(t, q, key)
                if len(vals) >= 2:
                    print(f"split [{q}] n={n} by {key} ({len(vals)})", flush=True)
                    for v in vals: go(f"{q}&{key}={quote_plus(v)}")
                    break
            else:
                print(f"UNSPLITTABLE [{q}] n={n}: both sort orders", flush=True)
                gaps.open("a").write(json.dumps({"q": q, "n": n}) + "\n")
                walk(q, "terlama", n); walk(q, "terbaru", n)
        dq.write(q + "\n"); dq.flush(); finished.add(q)
        print(f"done [{q}] n={n} unique={len(seen)}", flush=True)

    for y in range(1800, 1943):
        go(f"{base}&dari={y}&sampai={y}")
    print("list2 finished unique=", len(seen), flush=True)


MPN_RE = re.compile(r"https://mpn\.komdigi\.go\.id/arsip/page/(\d+)/sheet")


def parse_mpn(t):
    """Metadata + OCR text from an MPN SIDAK sheet page. Never touches /storage/resize/ images (robots)."""
    # metadata card = the block that starts at "Nama:" (the sidebar also has "Halaman: NN" nav links)
    i = t.find("Nama:")
    card = t[i:i + 600] if i >= 0 else ""

    def cut(label):
        m = re.search(label + r":\s*([^<\n]+)", card); return m.group(1).strip() if m else None
    # position of this sheet within its sibling list (the nav entry marked class "active")
    act = re.search(r'class="nav-link active"[^>]*>.*?Halaman:\s*(\d+)', t, re.S)
    ocr = None
    m = re.search(r"<h4>\s*Konten\s*</h4></p>\s*<br>\s*<p>(.*?)</p>", t, re.S)
    if m: ocr = html.unescape(re.sub(r"<[^>]+>", " ", m.group(1))).strip()
    sib = sorted(set(re.findall(r"/arsip/page/(\d+)/sheet", t)), key=int)
    lic = re.search(r'rel="license" href="([^"]+)"', t)
    return {"nama": cut("Nama"), "tipe": cut("Tipe"), "tanggal": cut("Tanggal"), "halaman": cut("Halaman"), "sheet_no_in_issue": act.group(1) if act else None,
            "ocr_text": ocr, "ocr_chars": len(ocr or ""), "sibling_page_ids": sib,
            "license": lic.group(1) if lic else None}


def stage_mpn(sleep, limit):
    dp = OUT / "detail.jsonl"; mp = OUT / "mpn.jsonl"
    have = done_ids(mp)
    todo = []
    for l in dp.open():
        r = json.loads(l); m = MPN_RE.match(r.get("source_url") or "")
        if m and r["id"] not in have: todo.append((r["id"], m.group(1), r["source_url"]))
    if limit: todo = todo[:limit]
    print(f"mpn todo={len(todo)}", flush=True)
    with mp.open("a") as f:
        for k, (i, pid, url) in enumerate(todo, 1):
            st, t = get(url)
            rec = {"id": i, "mpn_page_id": pid, "url": url, "status": st}
            if st == 200: rec.update(parse_mpn(t))
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if k % 100 == 0: f.flush(); print(f"mpn {k}/{len(todo)}", flush=True)
            time.sleep(sleep)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["list", "list2", "detail", "mpn"])
    ap.add_argument("--sleep", type=float, default=1.0)
    ap.add_argument("--order", default="")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    {"list": lambda: stage_list(a.sleep, a.order), "list2": lambda: stage_list2(a.sleep), "detail": lambda: stage_detail(a.sleep), "mpn": lambda: stage_mpn(a.sleep, a.limit)}[a.stage]()
