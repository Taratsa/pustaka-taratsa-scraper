#!/usr/bin/env python3
"""Scrape digital files from the ELSAM library catalogue (Perpustakaan ELSAM).

Source: https://perpustakaan.elsam.or.id/index.php?...&gmd=Digital_Files
  - listing  : index.php?<gmd=Digital_Files query>&page=N  (paginated, ~10/page)
  - detail   : index.php?p=show_detail&id=<id>             (schema.org microdata)
  - PDF      : index.php?p=fstream-pdf&fid=<fid>&bid=<id>  (served directly; the
               viewer page at p=fstream is only a wrapper around this route)

Metadata is read from the detail page microdata (title, authors, publisher,
place, year, ISBN, language, subjects, call number). Each PDF is downloaded
and embedded with that metadata via pustaka.pdf.embed_pdf_metadata. Nothing
is fetched from anywhere else.

Outputs (output/elsam/):
    books.json / books.csv   one row per catalogue id
    files/<id>.pdf           embedded PDFs
    download_log.jsonl       one line per download attempt
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import logging
import os
import re
import sys
import time
from typing import Dict, List, Optional

import requests

from pustaka.config import get_layout
from pustaka.pdf import embed_pdf_metadata

LOG = logging.getLogger("elsam")

BASE = "https://perpustakaan.elsam.or.id/index.php"
LISTING_QUERY = (
    "title=&author=&subject=&isbn=&publishyear=&location=0"
    "&gmd=Digital_Files&colltype=0&search=search"
)
UA = "Mozilla/5.0 (X11; Linux x86_64) pustaka-scraper/elsam"
PUBLISHER_FALLBACK = ""  # never invent a publisher; leave blank when the record has none

_LAYOUT = get_layout("elsam")
DEFAULT_OUT_DIR = _LAYOUT.out_dir
DEFAULT_FILES_DIR = _LAYOUT.files_dir


def _session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = UA
    return s


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def fetch_listing_ids(s: requests.Session, sleep: float) -> List[str]:
    """Walk every listing page and return unique catalogue ids in order."""
    ids: List[str] = []
    seen = set()
    page = 1
    while True:
        url = f"{BASE}?{LISTING_QUERY}" + ("" if page == 1 else f"&page={page}")
        r = s.get(url, timeout=90)
        r.raise_for_status()
        found = re.findall(r"p=show_detail&(?:amp;)?id=(\d+)", r.text)
        new = [i for i in found if i not in seen]
        for i in new:
            seen.add(i)
            ids.append(i)
        LOG.info("listing page %d: %d hits, %d new", page, len(set(found)), len(new))
        if not found or not new:
            break
        page += 1
        time.sleep(sleep)
    return ids


def parse_detail(text: str) -> Dict[str, object]:
    """Extract bibliographic fields from a detail page's schema.org microdata."""

    def props(name: str) -> List[str]:
        return [_clean(x) for x in re.findall(r'<[^>]+itemprop="%s"[^>]*>(.*?)</[a-z0-9]+>' % name, text, re.S)]

    def dd(label: str) -> str:
        m = re.search(r"<dt[^>]*>\s*" + re.escape(label) + r"\s*</dt>\s*<dd[^>]*>(.*?)</dd>", text, re.S)
        return _clean(m.group(1)) if m else ""

    titles = [t for t in props("name") if t and not t.lower().startswith("perpustakaan")]
    authors: List[str] = []
    for _, body in re.findall(r'<a[^>]*href="[^"]*author=([^"&]+)[^"]*"[^>]*>(.*?)</a>', text, re.S):
        name = _clean(body)
        if name and name not in authors and not name.lower().startswith("search"):
            authors.append(name)
    pub_names = props("publisher")
    dates = props("datePublished")
    subjects = [_clean(x) for x in re.findall(r"<a[^>]+subject=[^>]+>([^<]+)</a>", text)]
    fids = re.findall(r"p=fstream&(?:amp;)?fid=(\d+)&(?:amp;)?bid=\d+", text)
    return {
        "title": titles[0] if titles else "",
        "authors": authors,
        "publisher": pub_names[-1] if pub_names else "",
        "place": pub_names[0] if len(pub_names) > 1 else "",
        "year": dates[0] if dates else "",
        "isbn": dd("ISBN/ISSN") if dd("ISBN/ISSN") not in ("", "-") else "",
        "language": dd("Bahasa") if dd("Bahasa") not in ("", "-") else "",
        "physical": dd("Deskripsi Fisik") if dd("Deskripsi Fisik") not in ("", "-") else "",
        "call_no": dd("No. Panggil") if dd("No. Panggil") not in ("", "-") else "",
        "subjects": subjects,
        "fid": fids[0] if fids else "",
    }


def fetch_detail(s: requests.Session, cid: str, sleep: float) -> Dict[str, object]:
    r = s.get(f"{BASE}?p=show_detail&id={cid}", timeout=90)
    r.raise_for_status()
    time.sleep(sleep)
    rec = parse_detail(r.text)
    rec["id"] = cid
    rec["detail_url"] = f"{BASE}?p=show_detail&id={cid}"
    return rec


def download_pdf(s: requests.Session, rec: Dict[str, object], files_dir: str, sleep: float) -> Dict[str, object]:
    cid, fid = str(rec["id"]), str(rec["fid"])
    out = os.path.join(files_dir, f"{cid}.pdf")
    if os.path.exists(out) and os.path.getsize(out) > 10_000:
        return {"id": cid, "status": "exists", "path": out}
    url = f"{BASE}?p=fstream-pdf&fid={fid}&bid={cid}"
    tmp = out + ".part"
    try:
        r = s.get(url, timeout=300, stream=True)
        status = r.status_code
        ctype = r.headers.get("content-type", "")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
        with open(tmp, "rb") as f:
            magic = f.read(5)
        if status == 200 and magic == b"%PDF-":
            os.replace(tmp, out)
            time.sleep(sleep)
            return {"id": cid, "status": "ok", "path": out, "bytes": os.path.getsize(out)}
        os.remove(tmp)
        return {"id": cid, "status": "fail", "http": status, "type": ctype}
    except Exception as e:  # network / disk errors are recorded, not fatal
        if os.path.exists(tmp):
            os.remove(tmp)
        return {"id": cid, "status": "error", "error": str(e)[:120]}


def embed(rec: Dict[str, object], path: str, backup: bool) -> bool:
    authors = [str(a) for a in (rec.get("authors") or [])]
    subjects = [str(x) for x in (rec.get("subjects") or [])]
    try:
        embed_pdf_metadata(
            path,
            title=str(rec.get("title") or ""),
            author="; ".join(authors) or "Unknown",
            subject=str(rec.get("physical") or ""),
            keywords=", ".join(subjects),
            publisher=str(rec.get("publisher") or PUBLISHER_FALLBACK),
            publication_date=str(rec.get("year") or ""),
            description=str(rec.get("place") or ""),
            write_xmp=True,
            backup=backup,
        )
        return True
    except Exception as e:
        LOG.error("embed failed for %s: %s", rec.get("id"), e)
        return False


def write_manifest(out_dir: str, recs: List[Dict[str, object]]) -> None:
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "books.json"), "w", encoding="utf-8") as f:
        json.dump(recs, f, ensure_ascii=False, indent=1)
    cols = ["id", "title", "authors", "publisher", "place", "year", "isbn", "language",
            "physical", "call_no", "subjects", "fid", "detail_url", "pdf_status"]
    with open(os.path.join(out_dir, "books.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in recs:
            row = dict(r)
            row["authors"] = "; ".join(str(a) for a in (r.get("authors") or []))
            row["subjects"] = "; ".join(str(x) for x in (r.get("subjects") or []))
            w.writerow(row)


def _dedupe(ids: List[str]) -> List[str]:
    seen = set()
    out = []
    for i in ids:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", default=DEFAULT_OUT_DIR)
    ap.add_argument("--files-dir", default=DEFAULT_FILES_DIR)
    ap.add_argument("--sleep", type=float, default=0.5, help="pause between requests (seconds)")
    ap.add_argument("--metadata-only", action="store_true", help="collect metadata; do not download PDFs")
    ap.add_argument("--embed-backup", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="stop after N catalogue ids (0 = all)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    os.makedirs(args.files_dir, exist_ok=True)
    s = _session()
    ids = _dedupe(fetch_listing_ids(s, args.sleep))
    if args.limit:
        ids = ids[: args.limit]
    LOG.info("catalogue ids: %d", len(ids))

    log = open(os.path.join(args.out_dir, "download_log.jsonl"), "a", encoding="utf-8")
    recs: List[Dict[str, object]] = []
    for n, cid in enumerate(ids, 1):
        rec = fetch_detail(s, cid, args.sleep)
        if not rec.get("fid"):
            rec["pdf_status"] = "no-attachment"
            recs.append(rec)
            continue
        if args.metadata_only:
            rec["pdf_status"] = "not-downloaded"
            recs.append(rec)
            continue
        res = download_pdf(s, rec, args.files_dir, args.sleep)
        log.write(json.dumps(res, ensure_ascii=False) + "\n")
        log.flush()
        if res["status"] in ("ok", "exists"):
            rec["pdf_status"] = res["status"]
            rec["embedded"] = embed(rec, res["path"], args.embed_backup)
        else:
            rec["pdf_status"] = res["status"]
        recs.append(rec)
        if n % 25 == 0:
            LOG.info("progress %d/%d", n, len(ids))
            write_manifest(args.out_dir, recs)

    write_manifest(args.out_dir, recs)
    LOG.info(
        "done: %d records; pdf ok=%d exists=%d failed=%d no-attachment=%d",
        len(recs),
        sum(r.get("pdf_status") == "ok" for r in recs),
        sum(r.get("pdf_status") == "exists" for r in recs),
        sum(r.get("pdf_status") in ("fail", "error") for r in recs),
        sum(r.get("pdf_status") == "no-attachment" for r in recs),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
