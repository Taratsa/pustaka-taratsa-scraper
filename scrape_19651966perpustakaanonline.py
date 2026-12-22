#!/usr/bin/env python3
"""Scrape 19651966perpustakaanonline.wordpress.com via its public HTML.

The site's robots.txt permits ordinary site pages but the WordPress.com public
API host disallows /; therefore this script uses the site's own paginated
archive (10 article cards/page) and then each article page. The API is not
used.

Outputs under output/19651966perpustakaanonline/:
  listing.jsonl       article cards and page provenance
  posts.jsonl         article details, content HTML and image URLs
  categories.json     synthetic subject IDs from tag labels
  media.json          synthetic featured-image records consumed by the builder
  scrape_summary.json counts and reconciliation
"""
from __future__ import annotations

import html as htmlmod
import json
import os
import re
import sys
import time
from datetime import datetime
from urllib.parse import urljoin, urlparse

import requests
from lxml import html

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output", "19651966perpustakaanonline")
LISTING = os.path.join(OUT, "listing.jsonl")
POSTS = os.path.join(OUT, "posts.jsonl")
CATEGORIES = os.path.join(OUT, "categories.json")
MEDIA = os.path.join(OUT, "media.json")
SUMMARY = os.path.join(OUT, "scrape_summary.json")
BASE = "https://19651966perpustakaanonline.wordpress.com"
UA = ("PustakaTaratsa-Archiver/1.0 "
      "(https://pustaka.taratsa.id; non-commercial digital library; "
      "respects robots.txt)")


def sess() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = UA
    s.headers["Accept-Language"] = "id,en;q=0.8"
    return s


def fetch(s: requests.Session, url: str, *, allow_404: bool = False) -> requests.Response:
    for attempt in range(5):
        try:
            r = s.get(url, timeout=70)
        except requests.RequestException as exc:
            if attempt == 4:
                raise RuntimeError(f"GET {url}: {exc}") from exc
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 200:
            return r
        if allow_404 and r.status_code == 404:
            return r
        if r.status_code in (429, 500, 502, 503, 504):
            retry = r.headers.get("Retry-After")
            time.sleep(float(retry) if retry and retry.isdigit() else 3 * (attempt + 1))
            continue
        raise RuntimeError(f"GET {url}: HTTP {r.status_code}: {r.text[:100]}")
    raise RuntimeError(f"GET {url}: retry budget exhausted")


def text(node) -> str:
    return re.sub(r"\s+", " ", node.text_content()).strip() if node is not None else ""


def iso_date(value: str) -> str:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%Y-%m-%dT%H:%M:%S")
    except Exception:
        return value


def css_class_slug(c: str) -> str:
    return c[5:] if c.startswith("tag-") else c


def parse_cover(article) -> str:
    for node in article.xpath('.//*[contains(concat(" ", normalize-space(@class), " "), " entry-media ")]'):
        style = htmlmod.unescape(node.get("style") or "")
        m = re.search(r"background-image\s*:\s*url\((['\"]?)(.*?)\1\)", style, re.I)
        if m:
            return m.group(2).strip()
    return ""


def parse_listing_page(content: bytes, page: int) -> list[dict]:
    doc = html.fromstring(content)
    out = []
    for article in doc.xpath('//article[starts-with(@id, "post-")]'):
        pid = re.search(r"post-(\d+)", article.get("id") or "")
        title_node = article.xpath('.//*[contains(concat(" ", normalize-space(@class), " "), " entry-title ")]')
        link = title_node[0].xpath(".//a/@href") if title_node else []
        if not pid or not link:
            continue
        title = text(title_node[0]) if title_node else ""
        # listing excerpt is useful as a description fallback, but detail wins
        excerpt_nodes = article.xpath('.//*[contains(concat(" ", normalize-space(@class), " "), " entry-content ")]')
        times = article.xpath('.//time[@datetime]/@datetime')
        tags = [text(a) for a in article.xpath('.//a[@rel="tag"]') if text(a)]
        out.append({
            "id": int(pid.group(1)), "link": urljoin(BASE, link[0]),
            "title": title, "excerpt": text(excerpt_nodes[0]) if excerpt_nodes else "",
            "date": iso_date(times[0]) if times else "",
            "cover_url": urljoin(BASE, parse_cover(article)) if parse_cover(article) else "",
            "tags": tags, "page": page,
        })
    return out


def load_ids(path: str) -> set[int]:
    if not os.path.exists(path):
        return set()
    out = set()
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                out.add(json.loads(line)["id"])
            except Exception:
                pass
    return out


def stage_listing(s: requests.Session, last_page: int | None = None) -> list[dict]:
    os.makedirs(OUT, exist_ok=True)
    if last_page is None:
        # The observed archive has pages 1..237; stop at the first empty/404
        # page so this continues to work if the site grows or shrinks.
        last_page = 1000
    rows_by_id: dict[int, dict] = {}
    with open(LISTING, "w", encoding="utf-8") as out:
        for page in range(1, last_page + 1):
            url = BASE + ("/" if page == 1 else f"/page/{page}/")
            r = fetch(s, url, allow_404=True)
            if r.status_code == 404:
                print(f"listing page {page}: 404, stopping", flush=True)
                break
            rows = parse_listing_page(r.content, page)
            if not rows:
                print(f"listing page {page}: no posts, stopping", flush=True)
                break
            added = 0
            for row in rows:
                old = rows_by_id.get(row["id"])
                if old is None:
                    rows_by_id[row["id"]] = row
                    out.write(json.dumps(row, ensure_ascii=False) + "\n")
                    added += 1
                elif not old.get("cover_url") and row.get("cover_url"):
                    old["cover_url"] = row["cover_url"]
            out.flush()
            print(f"listing {page}: cards={len(rows)} new={added} unique={len(rows_by_id)}", flush=True)
            time.sleep(0.25)
    return list(rows_by_id.values())


def parse_detail(row: dict, content: bytes) -> dict:
    doc = html.fromstring(content)
    articles = doc.xpath('//article[starts-with(@id, "post-")]')
    if not articles:
        raise ValueError("no article element")
    article = articles[0]
    title_nodes = article.xpath('.//*[contains(concat(" ", normalize-space(@class), " "), " entry-title ")]')
    title = text(title_nodes[0]) if title_nodes else row["title"]
    bodies = article.xpath('.//*[contains(concat(" ", normalize-space(@class), " "), " entry-content ")]')
    if not bodies:
        raise ValueError("no entry-content")
    body = html.tostring(bodies[0], encoding="unicode", method="html")
    # Strip the outer entry-content wrapper; the builder accepts fragments.
    body = re.sub(r"^\s*<div[^>]*>\s*", "", body, count=1, flags=re.I)
    body = re.sub(r"\s*</div>\s*$", "", body, count=1, flags=re.I)
    times = article.xpath('.//time[@datetime]/@datetime')
    date = iso_date(times[0]) if times else row.get("date", "")
    author_nodes = article.xpath('.//*[contains(concat(" ", normalize-space(@class), " "), " author ")]')
    author_source = text(author_nodes[0]) if author_nodes else ""
    tag_nodes = article.xpath('.//a[@rel="tag"]')
    tags = [text(a) for a in tag_nodes if text(a)]
    if not tags:
        tags = [css_class_slug(c) for c in (article.get("class") or "").split() if c.startswith("tag-")]
    cover = parse_cover(article) or row.get("cover_url", "")
    cover = urljoin(row["link"], htmlmod.unescape(cover)) if cover else ""
    image_urls = []
    image_alts = {}
    for img in bodies[0].xpath('.//img'):
        src = img.get("src") or img.get("data-src") or ""
        if src:
            src = urljoin(row["link"], htmlmod.unescape(src))
            if src not in image_urls:
                image_urls.append(src)
                image_alts[src] = img.get("alt") or ""
        # Prefer the largest source in srcset for the offline EPUB.
        srcset = img.get("srcset") or ""
        candidates = []
        for part in srcset.split(","):
            m = re.match(r"\s*(\S+)\s+(\d+)w", part)
            if m:
                candidates.append((int(m.group(2)), urljoin(row["link"], htmlmod.unescape(m.group(1)))))
        if candidates:
            best = max(candidates)[1]
            if src in image_urls:
                image_urls[image_urls.index(src)] = best
                image_alts[best] = img.get("alt") or ""
            elif best not in image_urls:
                image_urls.append(best)
                image_alts[best] = img.get("alt") or ""
    # Some older posts use CSS background images in the content.
    for style in bodies[0].xpath('.//*[@style]/@style'):
        for m in re.finditer(r"background-image\s*:\s*url\((['\"]?)(.*?)\1\)", htmlmod.unescape(style), re.I):
            u = urljoin(row["link"], m.group(2).strip())
            if u not in image_urls:
                image_urls.append(u); image_alts[u] = ""
    if cover and cover not in image_urls:
        image_urls.append(cover); image_alts[cover] = ""
    return {
        "id": row["id"], "slug": urlparse(row["link"]).path.strip("/").split("/")[-1],
        "link": row["link"], "date": date, "title": {"rendered": title},
        "content": {"rendered": body}, "excerpt": {"rendered": row.get("excerpt", "")},
        "author_source": author_source, "tags_text": tags,
        "image_urls": image_urls, "image_alts": image_alts,
        "cover_url": cover, "fetched_from": BASE,
    }


def stage_details(s: requests.Session, rows: list[dict]) -> list[dict]:
    done = load_ids(POSTS)
    existing = []
    if os.path.exists(POSTS):
        existing = [json.loads(x) for x in open(POSTS, encoding="utf-8") if x.strip()]
    by_id = {x["id"]: x for x in existing}
    with open(POSTS, "a", encoding="utf-8") as out:
        for n, row in enumerate(rows, 1):
            if row["id"] in done:
                continue
            r = fetch(s, row["link"])
            try:
                detail = parse_detail(row, r.content)
            except Exception as exc:
                detail = {"id": row["id"], "link": row["link"], "title": {"rendered": row["title"]},
                          "content": {"rendered": ""}, "date": row.get("date", ""),
                          "error": f"{type(exc).__name__}: {exc}"}
            out.write(json.dumps(detail, ensure_ascii=False) + "\n")
            out.flush()
            by_id[detail["id"]] = detail
            if n % 50 == 0 or n == len(rows):
                print(f"details {n}/{len(rows)}; saved={len(by_id)}", flush=True)
            time.sleep(0.25)
    return list(by_id.values())


def write_builder_inputs(posts: list[dict]) -> None:
    tags = sorted({tag for p in posts for tag in p.get("tags_text", []) if tag})
    tag_ids = {tag: 100000 + i for i, tag in enumerate(tags)}
    categories = [{"id": i, "name": tag, "slug": re.sub(r"[^a-z0-9]+", "-", tag.lower()).strip("-")}
                 for tag, i in tag_ids.items()]
    media = {}
    for p in posts:
        p["categories"] = [tag_ids[tag] for tag in p.get("tags_text", []) if tag in tag_ids]
        # Existing builder expects a featured_media record; synthetic ID is
        # safe because no WordPress media API is used here.
        p["featured_media"] = p["id"]
        if p.get("cover_url"):
            media[str(p["id"])] = {"url": p["cover_url"], "alt": "", "caption": ""}
    with open(POSTS, "w", encoding="utf-8") as out:
        for p in sorted(posts, key=lambda x: x["id"]):
            out.write(json.dumps(p, ensure_ascii=False) + "\n")
    json.dump(categories, open(CATEGORIES, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(media, open(MEDIA, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["listing", "details", "all"])
    ap.add_argument("--last-page", type=int, default=400)
    a = ap.parse_args()
    s = sess()
    rows = stage_listing(s, a.last_page) if a.stage in ("listing", "all") else [json.loads(x) for x in open(LISTING, encoding="utf-8") if x.strip()]
    if a.stage in ("details", "all"):
        posts = stage_details(s, rows)
        write_builder_inputs(posts)
        errors = [p for p in posts if p.get("error")]
        summary = {
            "listing_cards_unique": len(rows), "detail_rows": len(posts),
            "detail_errors": len(errors), "empty_html": sum(not p.get("content", {}).get("rendered", "").strip() for p in posts),
            "image_urls": len({u for p in posts for u in p.get("image_urls", [])}),
            "tags": len({t for p in posts for t in p.get("tags_text", [])}),
            "pages_walked": max((r.get("page", 1) for r in rows), default=0),
        }
        json.dump(summary, open(SUMMARY, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(json.dumps(summary, indent=1), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
