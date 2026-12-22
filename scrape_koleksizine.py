#!/usr/bin/env python3
"""Harvest the zine files linked from koleksizine.blogspot.com.

Enumerates all Blogger posts, extracts the post's download link (mostly
MediaFire, some dead Ziddu), resolves it to a direct file, and stores one
file per post under output/koleksizine/files/. Resumable via manifest.json.
"""
from __future__ import annotations

import html
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse, parse_qs

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output", "koleksizine")
FILES = os.path.join(OUT, "files")
FEED = "https://koleksizine.blogspot.com/feeds/posts/default"
MANIFEST = os.path.join(OUT, "manifest.json")
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

S = requests.Session()
S.headers["User-Agent"] = UA


def text_of(h: str) -> str:
    h = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", h, flags=re.S | re.I)
    h = re.sub(r"<br\s*/?>|</p>|</div>", "\n", h, flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", " ", h))


def fetch_posts() -> list[dict]:
    rows, start = [], 1
    while True:
        r = S.get(FEED, params={"alt": "json", "max-results": 150,
                                "start-index": start}, timeout=90)
        r.raise_for_status()
        d = r.json()["feed"]
        batch = d.get("entry", [])
        rows.extend(batch)
        total = int(d.get("openSearch$totalResults", {}).get("$t", 0))
        print(f"feed start={start} got={len(batch)} total={total}", flush=True)
        if not batch or len(rows) >= total:
            break
        start += len(batch)
    return rows


def field(text: str, *labels: str) -> str:
    for lab in labels:
        m = re.search(lab + r"\s*:\s*([^\n]+)", text, re.I)
        if m:
            v = re.sub(r"\s+", " ", m.group(1)).strip(" :;-")
            if v:
                return v
    return ""


def pick_link(content: str) -> str:
    links = [html.unescape(x) for x in re.findall(r'href="([^"]+)"', content)]
    # prefer a host that still exists; ziddu is dead but keep it to report
    for l in links:
        if re.search(r"mediafire\.com", l, re.I):
            return l
    for l in links:
        if re.search(r"(ziddu|skydrive|1drv|drive\.google|dropbox|mega\.nz|4shared|\.pdf|\.epub|\.zip)", l, re.I):
            return l
    return ""


def slug(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:80] or "zine"


def mediafire_direct(url: str) -> str | None:
    r = S.get(url, timeout=90, allow_redirects=True)
    if r.status_code != 200:
        return None
    m = re.search(r"https://download[0-9]+\.mediafire\.com/[^\"'<> ]+", r.text)
    if not m:
        return None
    return html.unescape(m.group(0))


def download(item: dict) -> dict:
    url = item["download_page"]
    dest_base = os.path.join(FILES, item["slug"])
    if item.get("status") == "ok" and item.get("file") and os.path.exists(item["file"]):
        return item
    try:
        if "mediafire.com" in url:
            direct = mediafire_direct(url)
            if not direct:
                return {**item, "status": "failed", "error": "mediafire: no direct link"}
            with S.get(direct, stream=True, timeout=180) as r:
                if r.status_code != 200:
                    return {**item, "status": "failed", "error": f"mediafire http {r.status_code}"}
                ctype = r.headers.get("Content-Type", "")
                cd = r.headers.get("Content-Disposition", "")
                ext = ".pdf"
                m = re.search(r"filename\*?=(?:UTF-8''|\")?([^\";]+)", cd)
                if m:
                    nm = html.unescape(m.group(1))
                    e = os.path.splitext(nm)[1].lower()
                    if e in (".pdf", ".epub", ".zip", ".cbz", ".rar", ".jpg", ".png"):
                        ext = e
                elif ".epub" in ctype:
                    ext = ".epub"
                elif "zip" in ctype:
                    ext = ".zip"
                path = dest_base + ext
                tmp = path + ".part"
                n = 0
                with open(tmp, "wb") as fh:
                    for chunk in r.iter_content(1 << 16):
                        fh.write(chunk)
                        n += len(chunk)
                os.replace(tmp, path)
                return {**item, "status": "ok", "file": path, "bytes": n,
                        "content_type": ctype, "direct": direct}
        if "ziddu.com" in url:
            return {**item, "status": "failed", "error": "ziddu dead (service closed)"}
        return {**item, "status": "failed", "error": "unsupported host"}
    except Exception as exc:  # noqa: BLE001
        return {**item, "status": "failed", "error": f"{type(exc).__name__}: {exc}"[:160]}


def main() -> None:
    os.makedirs(FILES, exist_ok=True)
    posts = fetch_posts()
    items, seen = [], {}
    for e in posts:
        content = e.get("content", {}).get("$t", "")
        txt = text_of(content)
        title = html.unescape(e["title"]["$t"]).strip()
        link = pick_link(content)
        if not link:
            continue
        key = link.rstrip("/").split("?")[-1] if "?" in link else link
        item = {
            "title": title,
            "date": e["published"]["$t"][:10],
            "post_url": e["link"][0]["href"],
            "download_page": link,
            "editor": field(txt, "Editor", "Penulis", "Pengarang"),
            "year": field(txt, "Tahun Rilis", "Tahun"),
            "language": field(txt, "Bahasa", "Language").strip("[]") or "Bahasa nusantara",
            "content_note": re.sub(r"\s+", " ", txt.split("konten:")[-1].split("bahasa")[0]).strip()[:400] if "konten:" in txt.lower() else "",
            "slug": slug(title),
        }
        # same file linked twice (e.g. Masked Reader) -> keep first title
        if key in seen:
            continue
        seen[key] = title
        items.append(item)
    print(f"posts={len(posts)} with_link={len(items)} unique={len(seen)}", flush=True)

    done = {}
    if os.path.exists(MANIFEST):
        done = {x["post_url"]: x for x in json.load(open(MANIFEST))}
    queue = [x for x in items if done.get(x["post_url"], {}).get("status") != "ok"]
    print(f"to fetch: {len(queue)}", flush=True)

    results = dict(done)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for n, res in enumerate(pool.map(download, queue), 1):
            results[res["post_url"]] = res
            if n % 5 == 0 or res["status"] != "ok":
                print(f"[{n}/{len(queue)}] {res['status']:6} {res['title'][:52]:54} {res.get('error','')}", flush=True)
                json.dump(list(results.values()), open(MANIFEST, "w"), ensure_ascii=False, indent=1)
    json.dump(list(results.values()), open(MANIFEST, "w"), ensure_ascii=False, indent=1)
    ok = [x for x in results.values() if x["status"] == "ok"]
    print(f"done: ok={len(ok)} failed={len(results)-len(ok)} total={len(results)}")
    print(f"bytes={sum(x.get('bytes',0) for x in ok)/1e6:.1f} MB")


if __name__ == "__main__":
    main()
