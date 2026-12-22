#!/usr/bin/env python3
"""Per-issue pipeline for the Khastara newspaper batch: embed metadata -> compress -> upload -> (optionally) delete.

  embed     copy the downloaded PDF into work/<cat>/, write FULL metadata (Info + XMP), verify by reading back
  compress  if the file exceeds --max-mb, re-render images down an image-resolution ladder (keeps page count)
  upload    dedupe-check by title, upload with the exact Hermes-Upload/1.0 UA, verify on the book page
  all       embed -> compress -> upload -> delete local copy after a verified upload (bounded disk use)

Metadata policy: every value comes from the Perpusnas catalogue record for the title plus the issue date parsed
from the delivery filename. Nothing is invented; absent values stay absent.
"""
import argparse, fcntl, hashlib, html, json, os, re, shutil, subprocess, sys, tempfile, time, unicodedata
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent / "output" / "langka_colonial"
NEWS = ROOT / "khastara_news"
FILES = NEWS / "files"
WORK = NEWS / "work"
LEDGER = NEWS / "pipeline_ledger.jsonl"
UPLOG = NEWS / "upload_log.jsonl"
LOCK = NEWS / ".pipeline.lock"
ATTRIBUTION = "Hak Cipta Perpustakaan Nasional Republik Indonesia / Courtesy of the National Library of Indonesia"

sys.path.insert(0, str(Path(__file__).parent))
import pypdf
from pustaka.pdf import embed_pdf_metadata

sys.path.insert(0, "/home/xx/data/apps/agraria-upload")
import upload_agraria as u


def fold(t):
    if not t: return t
    t = (t.replace("\u2013", "-").replace("\u2014", "-").replace("\u2018", "'").replace("\u2019", "'")
          .replace("\u201c", '"').replace("\u201d", '"').replace("\u2026", "..."))
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode("ascii")


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def rights(r):
    return (f"CC BY-NC-ND 4.0. {ATTRIBUTION}. Source: Perpusnas Khastara, catalogue record {r['control_number']} "
            f"({r['source_url']}); use restricted to non-commercial reading, no derivatives.")


def clean_imprint(v):
    """Strip MARC/ISBD punctuation from a catalogue imprint without changing its words.
    '[s.n.]' (no publisher named) becomes empty: the rule is imprint, otherwise nothing."""
    v = (v or "").strip()
    if re.fullmatch(r"\[?\s*s\.?\s*n\.?\s*\]?\.?", v, re.I): return ""
    v = re.sub(r"\s+", " ", v)
    v = re.sub(r'"\s+', '"', v) if v.count('"') % 2 == 0 else v          # '" Orang' -> '"Orang'
    v = re.sub(r'\s+"', ' "', v); v = re.sub(r'\s+([,;:])', r"\1", v)
    v = re.sub(r"[\s,;:/]+$", "", v)                                      # keep a trailing '.' (N.V.)
    return v.strip()


def fields(r):
    desc = [f"{r['title']}" + (f", issue of {r['issue_date']}" if r["issue_date"] else "") + "."]
    if r.get("physical"): desc.append(f"Physical description: {r['physical']}.")
    if r.get("subject"): desc.append(f"Subject: {r['subject']}.")
    desc.append(f"Catalogue: Perpusnas Khastara {r['control_number']} / {r['bib_id']}, {r.get('call_number') or '-'}, "
                f"DDC {r.get('ddc') or '-'}, {r.get('worksheet') or 'Terbitan Berkala'}, language {r.get('language_code') or '-'}.")
    desc.append(f"Source: {r['source_url']}")
    kw = "; ".join(x for x in [r.get("worksheet"), f"DDC {r['ddc']}" if r.get("ddc") else "", r.get("call_number") or ""] if x)
    imprint = clean_imprint(r.get("publisher"))      # author = imprint; empty when the catalogue has none
    return dict(title=fold(r["display_title"]), author=fold(imprint),
                subject=fold(r.get("subject") or ""), keywords=kw, publisher=fold(imprint),
                publication_date=r.get("issue_date") or "", description=" ".join(desc))


def add_extra(path, r):
    w = pypdf.PdfWriter(clone_from=pypdf.PdfReader(str(path)))
    rt = rights(r)
    w.add_metadata({"/Rights": rt, "/Source": r["source_url"], "/KhastaraControlNo": r["control_number"]})
    md = w._root_object.get("/Metadata")
    if md is not None:
        x = md.get_object().get_data().decode("utf-8", "replace")
        extra = (f'<dc:rights><rdf:Alt><rdf:li xml:lang="x-default">{html.escape(rt)}</rdf:li></rdf:Alt></dc:rights>'
                 f'<dc:identifier>{html.escape(r["control_number"])}</dc:identifier>'
                 f'<dc:source>{html.escape(r["source_url"])}</dc:source>'
                 f'<dc:language><rdf:Bag><rdf:li>{html.escape(r.get("language_code") or "ind")}</rdf:li></rdf:Bag></dc:language>')
        if "</rdf:Description>" in x:
            md.get_object().set_data(x.replace("</rdf:Description>", extra + "</rdf:Description>", 1).encode("utf-8"))
    fd, tmp = tempfile.mkstemp(prefix=".x-", suffix=".tmp", dir=str(path.parent)); os.close(fd)
    with open(tmp, "wb") as f: w.write(f)
    os.replace(tmp, path)


def work_path(r):
    return WORK / r["cat"] / (re.sub(r"\.pdf$", "", r["name"], flags=re.I) + ".pdf")


def do_embed(r):
    src = FILES / r["cat"] / r["name"]
    if not src.exists(): return None, "source missing"
    dst = work_path(r); dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    p0 = len(pypdf.PdfReader(str(dst)).pages)
    f = fields(r)
    embed_pdf_metadata(str(dst), write_xmp=True, **f)
    add_extra(dst, r)
    info = pypdf.PdfReader(str(dst)).metadata or {}
    checks = {"pages": len(pypdf.PdfReader(str(dst)).pages) == p0, "title": info.get("/Title") == f["title"],
              "publisher": (info.get("/Publisher") or "") == f["publisher"], "rights": "CC BY-NC-ND" in (info.get("/Rights") or ""),
              "date": (info.get("/Date") or "").startswith("D:") or not f["publication_date"]}
    bad = [k for k, v in checks.items() if not v]
    return ({"status": "embedded", "pages": p0, "checks": checks} if not bad else
            {"status": "embed_failed", "bad": bad})


def do_compress(r, dst, max_mb, ladder):
    mb = dst.stat().st_size / 1e6
    if mb <= max_mb: return {"status": "not_needed", "mb": round(mb, 1)}
    pages0 = len(pypdf.PdfReader(str(dst)).pages); tried = []
    for dpi in ladder:
        tmp = dst.with_suffix(".gs.pdf")
        cmd = ["gs", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.5",
               f"-sOutputFile={tmp}", "-dDetectDuplicateImages=true",
               "-dDownsampleColorImages=true", "-dColorImageDownsampleType=/Bicubic", f"-dColorImageResolution={dpi}",
               "-dColorImageDownsampleThreshold=1.0", "-dDownsampleGrayImages=true", "-dGrayImageDownsampleType=/Bicubic",
               f"-dGrayImageResolution={dpi}", "-dGrayImageDownsampleThreshold=1.0",
               "-dDownsampleMonoImages=true", f"-dMonoImageResolution={max(dpi*2,300)}",
               "-dAutoFilterColorImages=false", "-dColorImageFilter=/DCTEncode",
               "-dAutoFilterGrayImages=false", "-dGrayImageFilter=/DCTEncode", str(dst)]
        try:
            subprocess.run(cmd, check=True, capture_output=True, timeout=900)
            s = tmp.stat().st_size / 1e6
            okpages = len(pypdf.PdfReader(str(tmp)).pages) == pages0
            tried.append({"dpi": dpi, "mb": round(s, 1), "pages_ok": okpages})
            if okpages and s < mb * 0.98 and s <= max_mb:
                tmp.replace(dst); return {"status": "compressed", "from_mb": round(mb, 1), "mb": round(s, 1), "dpi": dpi}
        except Exception as e:
            tried.append({"dpi": dpi, "error": type(e).__name__})
        finally:
            if tmp.exists(): tmp.unlink()
    return {"status": "cannot_reach_limit", "from_mb": round(mb, 1), "tried": tried}


def upload_one(r, dst):
    s, csrf = u.new_session()
    title = fold(r["display_title"])[:300]
    try:
        ck = s.get(u.BASE + "/api/webhook/check", params={"title": title, "format": "pdf"}, timeout=60)
    except Exception as e:
        return {"status": "check_transient", "error": str(e)[:70]}
    if ck.status_code != 200: return {"status": "check_transient", "http": ck.status_code}
    hits = [b for b in ck.json().get("results", []) if b.get("exact_match") and b.get("has_format")]
    if hits: return {"status": "exists", "book": hits[0].get("book_id")}
    try:
        code, body = u.upload(s, csrf, dst)
    except Exception as e:
        return {"status": "failed", "error": f"{type(e).__name__}: {str(e)[:60]}"}
    loc = ""
    try: loc = json.loads(body).get("location", "")
    except Exception: pass
    m = re.search(r"/book/(\d+)", loc or "")
    if not m: return {"status": "failed", "http": code, "body": (body or "")[:120]}
    bid = m.group(1); time.sleep(2)
    page = s.get(f"{u.BASE}/book/{bid}/", timeout=40)
    fm = sorted(set(re.findall(rf"/read/{bid}/(\w+)", page.text)))
    return {"status": "uploaded" if "pdf" in fm else "unverified", "book": bid, "formats": fm}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["embed", "compress", "upload", "all", "status"])
    ap.add_argument("--cats", default="")
    ap.add_argument("--matched", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--max-mb", type=float, default=30)
    ap.add_argument("--ladder", default="150,130,110,100,90,80,72")
    ap.add_argument("--delete-after-upload", action="store_true")
    a = ap.parse_args()
    ladder = [int(x) for x in a.ladder.split(",")]

    M = json.load(open(NEWS / ("matched.json" if a.matched else "manifest.json")))
    want = {c for c in a.cats.split(",") if c}
    if want: M = [r for r in M if r["cat"] in want]

    led = {}
    if LEDGER.exists():
        for l in open(LEDGER):
            x = json.loads(l); led[(x["cat"], x["name"])] = x
    if a.cmd == "status":
        from collections import Counter
        print(Counter(x.get("stage", "?") for x in led.values())); return

    lock = open(LOCK, "w")
    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError: sys.exit("another pipeline run holds the lock")

    n = 0
    for r in M:
        if a.limit and n >= a.limit: break
        k = (r["cat"], r["name"]); st = led.get(k, {})
        dst = work_path(r)
        if a.cmd in ("embed", "all") and st.get("stage") != "embedded":
            if not (FILES / r["cat"] / r["name"]).exists(): continue
            n += 1
            res = do_embed(r); st = {**st, **res, "cat": r["cat"], "name": r["name"], "stage": res["status"]}
            print(st["stage"], r["name"][:60], flush=True)
        if a.cmd in ("compress", "all") and st.get("stage") == "embedded" and dst.exists():
            res = do_compress(r, dst, a.max_mb, ladder)
            st = {**st, "compress": res, "stage": "compressed" if res["status"] in ("compressed", "not_needed") else res["status"]}
            print(st["stage"], r["name"][:60], res.get("mb", res.get("from_mb")), res.get("dpi", ""), flush=True)
        if a.cmd in ("upload", "all") and st.get("stage") == "compressed" and dst.exists():
            res = upload_one(r, dst)
            st = {**st, "upload": res, "stage": res["status"]}
            print(st["stage"], r["name"][:55], res.get("book", ""), flush=True)
            if res["status"] in ("uploaded", "exists") and a.delete_after_upload:
                dst.unlink(missing_ok=True); st["local_deleted"] = True
            if res["status"] in ("failed", "unverified"):
                open(LEDGER, "a").write(json.dumps(st, ensure_ascii=False) + "\n"); print("  stopping on", res["status"], flush=True); break
        if st: open(LEDGER, "a").write(json.dumps(st, ensure_ascii=False) + "\n"); led[k] = st
        time.sleep(1)
    print("run done", flush=True)


main()
