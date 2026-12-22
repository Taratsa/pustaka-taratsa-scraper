"""Check the NEW id.anarchistlibraries.net entries (no upload).

Per slug in output/anarchist_check_20261209/new_slugs.json:
  - detail page -> title/authors/publication/language/topics/pubdate/source (parse() from
    scrape_anarchist_latest, fetched here with the identified archiver UA)
  - /library/<slug>.epub -> download, zip-test, read the OPF dc: fields
  - Taratsa duplicate check, title + format=epub (exact_match AND has_format = duplicate)
Writes output/anarchist_check_20261209/{report.json,detail/,epub/}. Resumable on detail/epub files.
"""

import io
import json
import os
import re
import time
import zipfile

import requests

from scrape_anarchist_latest import parse
from upload_sea import check, load_cookies, make_session

OUT = "output/anarchist_check_20261209"
SRC = "https://id.anarchistlibraries.net"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"

os.makedirs(os.path.join(OUT, "detail"), exist_ok=True)
os.makedirs(os.path.join(OUT, "epub"), exist_ok=True)
slugs = json.load(open(os.path.join(OUT, "new_slugs.json")))

src = requests.Session()
src.headers["User-Agent"] = UA
ts = make_session(load_cookies())


def norm(t):
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", t.lower()).split())


def strip(x):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x)).strip()


rows = []
for i, slug in enumerate(slugs, 1):
    dp = os.path.join(OUT, "detail", slug + ".html")
    if not os.path.exists(dp):
        r = src.get(f"{SRC}/library/{slug}", timeout=120)
        if r.status_code != 200:
            rows.append({"slug": slug, "detail_http": r.status_code})
            print(i, slug, "DETAIL", r.status_code, flush=True)
            continue
        open(dp, "w", encoding="utf-8").write(r.text)
        time.sleep(1.2)
    row = parse(slug, open(dp, encoding="utf-8", errors="replace").read())
    row["detail_http"] = 200

    ep = os.path.join(OUT, "epub", slug + ".epub")
    if not os.path.exists(ep):
        er = src.get(f"{SRC}/library/{slug}.epub", timeout=180)
        row["epub_http"] = er.status_code
        if er.status_code == 200 and er.content[:2] == b"PK":
            open(ep, "wb").write(er.content)
        time.sleep(1.2)
    if os.path.exists(ep):
        row["epub_bytes"] = os.path.getsize(ep)
        try:
            z = zipfile.ZipFile(ep)
            row["epub_zip_ok"] = z.testzip() is None
            opf_path = re.search(r'full-path="([^"]+\.opf)"', z.read("META-INF/container.xml").decode("utf-8", "replace")).group(1)
            opf = z.read(opf_path).decode("utf-8", "replace")
            row["opf"] = {t: [strip(v) for v in re.findall(rf"<dc:{t}\b[^>]*>(.*?)</dc:{t}>", opf, re.S | re.I)]
                          for t in ("title", "creator", "publisher", "date", "language", "subject", "description", "source")}
        except Exception as e:
            row["epub_zip_ok"] = False
            row["epub_error"] = repr(e)[:80]
    else:
        row.setdefault("epub_http", None)

    title = row.get("title") or ""
    row["taratsa"] = {}
    if title:
        try:
            d = check(ts, title, "epub")
            res = d.get("results") or []
            exact = [x for x in res if norm(x.get("title", "")) == norm(title)]
            row["taratsa"] = {
                "count": d.get("count"),
                "exact_title": [{"book_id": x.get("book_id"), "formats": x.get("formats")} for x in exact],
                "exact_epub": [x.get("book_id") for x in exact if x.get("has_format")],
                "related": [x.get("title") for x in res[:3]],
            }
        except Exception as e:
            row["taratsa"] = {"error": str(e)[:80]}
    rows.append(row)
    print(f"{i}/{len(slugs)} {title[:55]!r} | {row.get('language')} | epub={row.get('epub_http')} "
          f"ok={row.get('epub_zip_ok')} exact_epub={row['taratsa'].get('exact_epub')}", flush=True)
    time.sleep(0.5)

json.dump(rows, open(os.path.join(OUT, "report.json"), "w"), ensure_ascii=False, indent=1)
print("saved", len(rows))
