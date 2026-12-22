"""Scrape OnnoWiki (onnocenter.or.id/wiki) namespace-0 articles via the MediaWiki API.

Per non-redirect article it saves output/onnocenter/pages/<pageid>.json with:
  - parsed body HTML (action=parse), categories, displaytitle
  - revision history summary (last edit timestamp, distinct editors)
Resumable: pages already on disk are skipped.

The origin currently serves an expired TLS certificate, so verification is
disabled for these read-only GET requests.
"""

import argparse
import concurrent.futures as cf
import json
import logging
import os
import time

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

API = "https://onnocenter.or.id/wiki/api.php"
OUT = "output/onnocenter"
PAGES_DIR = os.path.join(OUT, "pages")
TITLES_FILE = os.path.join(OUT, "titles.json")
UA = "PustakaTaratsa-Archiver/1.0 (+ardy)"

log = logging.getLogger("onnocenter")


def session() -> requests.Session:
    s = requests.Session()
    s.verify = False
    s.headers["User-Agent"] = UA
    return s


def get_json(s: requests.Session, params: dict, retries: int = 4) -> dict:
    last = None
    for attempt in range(retries):
        try:
            r = s.get(API, params={**params, "format": "json", "formatversion": 2}, timeout=90)
            r.raise_for_status()
            d = r.json()
            if "error" in d:
                raise RuntimeError(f"API error: {d['error'].get('code')}")
            return d
        except (requests.RequestException, ValueError, RuntimeError) as e:
            last = e
            time.sleep(2 ** attempt)
    raise RuntimeError(f"API failed after {retries} tries: {last}")


def list_titles(s: requests.Session) -> list:
    if os.path.exists(TITLES_FILE):
        with open(TITLES_FILE, encoding="utf-8") as f:
            return json.load(f)
    titles, cont = [], {}
    while True:
        d = get_json(s, {"action": "query", "list": "allpages", "aplimit": "max",
                         "apnamespace": 0, "apfilterredir": "nonredirects", **cont})
        titles += [p["title"] for p in d["query"]["allpages"]]
        if "continue" not in d:
            break
        cont = d["continue"]
    os.makedirs(OUT, exist_ok=True)
    with open(TITLES_FILE, "w", encoding="utf-8") as f:
        json.dump(titles, f, ensure_ascii=False)
    return titles


def page_path(pageid) -> str:
    return os.path.join(PAGES_DIR, f"{pageid}.json")


def revision_info(s: requests.Session, title: str) -> dict:
    """Full revision history for one page (paginated): last edit + distinct editors."""
    users, last_edit, created, count, cont = set(), "", "", 0, {}
    while True:
        d = get_json(s, {"action": "query", "prop": "revisions", "rvprop": "timestamp|user",
                         "rvlimit": "max", "titles": title, **cont})
        page = d["query"]["pages"][0]
        for r in page.get("revisions", []):  # newest first
            count += 1
            if not last_edit:
                last_edit = r.get("timestamp", "")
            created = r.get("timestamp", "") or created  # oldest seen last
            if r.get("user"):
                users.add(r["user"])
        if "continue" not in d:
            break
        cont = d["continue"]
    return {"last_edit": last_edit, "created": created, "contributors": sorted(users),
            "revision_count_fetched": count}


def fetch_one(s: requests.Session, title: str):
    """Return the page record, or None if it is already on disk (resume)."""
    d = get_json(s, {"action": "parse", "page": title,
                     "prop": "text|displaytitle|categories", "disableeditsection": "1"})["parse"]
    pageid = d["pageid"]
    if os.path.exists(page_path(pageid)):
        return None
    info = revision_info(s, title)
    return {
        "title": d.get("title", title),
        "pageid": pageid,
        "displaytitle": d.get("displaytitle", ""),
        "html": d["text"],
        "categories": [c["category"] for c in d.get("categories", [])],
        "last_edit": info["last_edit"],
        "created": info["created"],
        "touched": d.get("touched", ""),
        "contributors": info["contributors"],
        "revision_count_fetched": info["revision_count_fetched"],
        "url": f"https://onnocenter.or.id/wiki/index.php/{title.replace(' ', '_')}",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    os.makedirs(PAGES_DIR, exist_ok=True)

    s = session()
    titles = list_titles(s)
    if args.limit:
        titles = titles[: args.limit]
    log.info("titles: %d", len(titles))

    ok = skipped = failed = 0
    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch_one, s, t): t for t in titles}
        for n, fut in enumerate(cf.as_completed(futs), 1):
            t = futs[fut]
            try:
                rec = fut.result()
            except Exception as e:  # keep going; rerun resumes
                failed += 1
                log.error("fetch failed %r: %s", t, e)
                continue
            if rec is None:
                skipped += 1
            else:
                tmp = page_path(rec["pageid"]) + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(rec, f, ensure_ascii=False)
                os.replace(tmp, page_path(rec["pageid"]))
                ok += 1
            if n % 250 == 0:
                log.info("progress %d/%d (new %d, existing %d, failed %d)",
                         n, len(titles), ok, skipped, failed)

    log.info("done: new %d, existing %d, failed %d", ok, skipped, failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
