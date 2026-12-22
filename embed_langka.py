#!/usr/bin/env python3
"""Embed Langka-derived metadata into COPIES of the downloaded originals (originals are never modified).

in : output/langka_colonial/manifest.json  (+ originals/)
out: output/langka_colonial/embedded/<source>/<name>.pdf, embed_ledger.jsonl
Verification per file: page count unchanged, metadata reads back, original sha256 still equal to the manifest."""
import hashlib, html, json, re, shutil, sys, tempfile, unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pypdf
from pustaka.pdf import embed_pdf_metadata

ROOT = Path(__file__).parent / "output" / "langka_colonial"
OUTD = ROOT / "embedded"
LEDGER = ROOT / "embed_ledger.jsonl"
# No publisher fallback: the host (Taratsa) is not the publisher. Where the
# catalogue gives no imprint, leave the field empty rather than invent one.
PUBLISHER = ""


def fold(t):
    """ASCII-fold title/author/publisher: Taratsa (Calibre-Web) bounces non-ASCII authors and silently mangles publishers.
    Typographic punctuation that NFKD does not decompose is mapped explicitly. Description/rights keep full Unicode."""
    if not t: return t
    t = (t.replace("\u2013", "-").replace("\u2014", "-").replace("\u2018", "'").replace("\u2019", "'")
          .replace("\u201c", '"').replace("\u201d", '"').replace("\u2026", "..."))
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode("ascii")


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def rights_for(r):
    if r["source"] == "commons":
        lic = r.get("licence") or "licence not read"
        return (f"{lic}. Source: Wikimedia Commons ({r['source_url']}); digitised by Museum Dewantara Kirti Griya / "
                f"Dinas Perpustakaan dan Arsip Daerah Yogyakarta where stated. Licence taken from the Commons file page; "
                f"{r.get('licence_url') or ''}").strip()
    return (f"Licence not stated by the source. Source: Marxists Internet Archive ({r['source_url']}). "
            f"Verify terms before redistribution.")


def fields(r):
    desc = []
    if r.get("description"): desc.append(r["description"])
    desc.append(f"Sumber: {r.get('source_credit') or r['source']}. Langka: {r['primary_id']}"
                + (f" (+{r['n_records'] - 1} catatan artikel)" if r["n_records"] > 1 else "") + f". {r['source_url']}")
    subj = "; ".join(x for x in [r.get("jenis"), (r.get("koleksi") or "").replace(" · ", " / ")] if x)
    return dict(title=fold(r["title"]), author=fold(r.get("author")) or "Unknown", subject=subj, keywords="Pustaka Langka; arsip kolonial",
                publisher=fold(r.get("publisher")) or PUBLISHER, publication_date=str(r.get("date") or ""), description=" ".join(desc))


def add_extra(path, r):
    reader = pypdf.PdfReader(str(path))
    w = pypdf.PdfWriter(clone_from=reader)
    rights = rights_for(r)
    w.add_metadata({"/Rights": rights, "/Source": r["source_url"], "/LangkaID": r["primary_id"]})
    md = w._root_object.get("/Metadata")
    if md is not None:
        x = md.get_object().get_data().decode("utf-8", "replace")
        extra = (f'<dc:rights><rdf:Alt><rdf:li xml:lang="x-default">{html.escape(rights)}</rdf:li></rdf:Alt></dc:rights>'
                 f'<dc:identifier>langka:{html.escape(r["primary_id"])}</dc:identifier>'
                 f'<dc:source>{html.escape(r["source_url"])}</dc:source>')
        if r.get("lang"):
            extra += f'<dc:language><rdf:Bag><rdf:li>{r["lang"]}</rdf:li></rdf:Bag></dc:language>'
        if "</rdf:Description>" in x:
            md.get_object().set_data(x.replace("</rdf:Description>", extra + "</rdf:Description>", 1).encode("utf-8"))
    fd, tmp = tempfile.mkstemp(prefix=".x-", suffix=".tmp", dir=str(path.parent)); import os; os.close(fd)
    with open(tmp, "wb") as f:
        w.write(f)
    os.replace(tmp, path)


def main():
    M = json.load(open(ROOT / "manifest.json"))
    done = set()
    if LEDGER.exists():
        done = {json.loads(l)["file"] for l in open(LEDGER) if json.loads(l).get("status") == "embedded"}
    n = ok = 0
    for r in M:
        if r["file"] in done: continue
        n += 1
        src0 = ROOT / r["file"]
        _c = ROOT / "compressed" / r["source"] / (src0.name if src0.name.lower().endswith(".pdf") else src0.name + ".pdf")
        src = _c if _c.exists() else src0   # compressed copy (if any) is the embed source; the original is never touched
        dst = OUTD / r["source"] / (src.name if src.name.lower().endswith(".pdf") else src.name + ".pdf")
        rec = {"file": r["file"], "out": str(dst.relative_to(ROOT)), "primary_id": r["primary_id"]}
        try:
            if sha(src0) != r["sha256"]: raise RuntimeError("original sha256 changed")
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            pages0 = len(pypdf.PdfReader(str(src)).pages)
            f = fields(r)
            embed_pdf_metadata(str(dst), write_xmp=True, **f)
            add_extra(dst, r)
            rd = pypdf.PdfReader(str(dst)); info = rd.metadata or {}
            checks = {"pages": len(rd.pages) == pages0, "title": info.get("/Title") == f["title"],  # f["title"] is already ASCII-folded
                      "author": info.get("/Author") == f["author"], "rights": bool(info.get("/Rights")),
                      "xmp": rd.trailer["/Root"].get("/Metadata") is not None, "orig_untouched": sha(src0) == r["sha256"]}
            bad = [k for k, v in checks.items() if not v]
            if bad: raise RuntimeError("verify failed: " + ",".join(bad))
            rec.update(status="embedded", compressed=(src != src0), pages=pages0, out_bytes=dst.stat().st_size, checks=checks); ok += 1
        except Exception as e:
            rec.update(status="failed", error=f"{type(e).__name__}: {e}")
            if dst.exists(): dst.unlink()
        open(LEDGER, "a").write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(rec["status"], r["source"], src.name[:60], rec.get("error", ""), flush=True)
    print("done", ok, "/", n, flush=True)


main()
