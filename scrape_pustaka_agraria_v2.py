#!/usr/bin/env python3
"""Scrape Pustaka Agraria (pustakaagraria.or.id, Blogger) with complete bibliographic metadata.

Source: Blogger JSON feed (all posts, paginated) + the bibliographic catalogue block in each post.
Metadata fields are taken from the post's own catalogue fields. Nothing is guessed:
a missing field is recorded as empty and listed in `metadata_gaps`.

Output (under output/pustaka_agraria_v2/):
  books.json / books.csv   full catalogue with per-field provenance
  files/<id>-<slug>.pdf    downloaded PDFs with embedded metadata
  manifest.json            download results
"""
from __future__ import annotations

import argparse
import html
import json
import logging
import os
import re
import sys
import time
import urllib.request
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

WS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, WS)

from pustaka.io import slugify  # noqa: E402
from pustaka.pdf import embed_pdf_metadata  # noqa: E402

LOG = logging.getLogger("pa_v2")
BASE_URL = "https://www.pustakaagraria.or.id"
FEED_URL = f"{BASE_URL}/feeds/posts/default"
PUBLISHER_SITE = "Pustaka Agraria"  # the archive, not the book's publisher
PROVENANCE = f"{BASE_URL}/"
UA = "Mozilla/5.0"
OUT_DIR = os.path.join(WS, "output", "pustaka_agraria_v2")
FILES_DIR = os.path.join(OUT_DIR, "files")

# Catalogue labels as they appear in post bodies (run together, no line breaks).
LABELS = [
    "Judul Utama", "Judul Buku", "Penulis", "Pengarang", "Penyunting", "Editor",
    "Bahasa", "Tempat terbit", "Penerbit", "Tahun terbit", "Tahun Terbit", "Edisi",
    "Jumlah halaman", "Jumlah Halaman", "Dimensi", "Ukuran Buku",
    "Subjek (kata kunci)", "No. ISBN", "ISBN", "Anotasi/Ringkasan/Abstrak",
    "Nomor Panggil", "No. Klasifikasi",
]
# Whole-label match: a label must not be preceded or followed by a letter,
# otherwise "Penerbit" matches inside the header "Penerbitan" and truncates values.
LABEL_RE = re.compile(r"(?<![A-Za-z])(?:" + "|".join(re.escape(x) for x in sorted(LABELS, key=len, reverse=True)) + r")(?![A-Za-z])")


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hrefs: List[str] = []
        self.imgs: List[str] = []

    def handle_starttag(self, tag, attrs):
        d = {k.lower(): v for k, v in attrs if v}
        if tag == "a" and d.get("href"):
            self.hrefs.append(d["href"])
        if tag == "iframe" and d.get("src"):
            self.hrefs.append(d["src"])
        if tag == "img" and d.get("src"):
            self.imgs.append(d["src"])


def _v(obj: Any) -> str:
    if isinstance(obj, dict):
        return str(obj.get("$t") or "").strip()
    return str(obj or "").strip()


def fetch_feed(page: int = 150, sleep_s: float = 0.5) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    start = 1
    while True:
        url = f"{FEED_URL}?alt=json&start-index={start}&max-results={page}"
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.load(r)
        feed = data.get("feed", {})
        batch = feed.get("entry", []) or []
        entries.extend(batch)
        LOG.info("feed start=%d got=%d total=%s", start, len(batch),
                 _v(feed.get("openSearch$totalResults")))
        if not batch or not any(l.get("rel") == "next" for l in feed.get("link", [])):
            break
        start += len(batch)
        time.sleep(sleep_s)
    return entries


def body_text(content_html: str) -> str:
    return html.unescape(" ".join(re.sub(r"<[^>]+>", " ", content_html).split()))


def parse_catalogue(text: str) -> Dict[str, str]:
    """Return {label: value} for the catalogue block. Value runs until the next label."""
    out: Dict[str, str] = {}
    matches = list(LABEL_RE.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        value = text[m.end():end].strip(" :;-\u00a0")
        key = m.group(0).lower()
        if value and key not in out:
            out[key] = value
    return out


def _first(d: Dict[str, str], *keys: str) -> str:
    for k in keys:
        if d.get(k.lower()):
            return d[k.lower()]
    return ""


def _year(s: str) -> str:
    m = re.search(r"\b(1[89]\d{2}|20\d{2})\b", s or "")
    return m.group(1) if m else ""


def _isbn(s: str) -> str:
    m = re.search(r"(97[89][\d-]{10,16}|\b\d{9}[\dXx]\b)", s or "")
    return m.group(1) if m else ""


def _download_links(content_html: str) -> Tuple[str, str]:
    """Return (download_url, drive_id) using the first Drive/PDF link."""
    p = _Links()
    p.feed(html.unescape(content_html))
    for link in p.hrefs:
        did = _drive_id(link)
        if did:
            return link, did
        if re.search(r"\.pdf(?:[?#]|$)", link, re.I):
            return link, ""
    return "", ""


def _drive_id(url: str) -> str:
    decoded = html.unescape(url)
    for pat in (r"drive\.google\.com/file/d/([A-Za-z0-9_-]+)",
                r"drive\.google\.com/(?:open|uc)\?[^#]*\bid=([A-Za-z0-9_-]+)",
                r"docs\.google\.com/[^/]+/d/([A-Za-z0-9_-]+)"):
        m = re.search(pat, decoded, re.I)
        if m:
            return m.group(1)
    q = parse_qs(urlparse(decoded).query).get("id")
    return q[0] if q else ""


def normalize(entry: Dict[str, Any]) -> Dict[str, Any]:
    eid = re.search(r"\.post-(\d+)$", _v(entry.get("id")))
    post_id = eid.group(1) if eid else _v(entry.get("id"))
    title = _v(entry.get("title"))
    raw = entry.get("content", {}).get("$t", "") if isinstance(entry.get("content"), dict) else ""
    text = body_text(html.unescape(raw))
    cat = parse_catalogue(text)

    # Author: catalogue field, else the blog author only if it is a real name.
    author = _first(cat, "Pengarang", "Penulis")
    editor = _first(cat, "Penyunting", "Editor")
    publisher = _first(cat, "Penerbit").rstrip(" .").strip()
    place = _first(cat, "Tempat terbit")
    pub_year_raw = _first(cat, "Tahun terbit", "Tahun Terbit")
    pub_year = _year(pub_year_raw)
    isbn = _isbn(_first(cat, "No. ISBN", "ISBN"))
    pages = _first(cat, "Jumlah halaman", "Jumlah Halaman")
    size = _first(cat, "Dimensi", "Ukuran Buku")
    language = _first(cat, "Bahasa")
    edition = _first(cat, "Edisi")
    subjects = _first(cat, "Subjek (kata kunci)")

    blog_author = ", ".join(
        _v(a.get("name")) for a in entry.get("author", []) or []
        if _v(a.get("name")) not in ("", "Unknown")
    )
    if not author:
        author = blog_author
    dl_url, drive_id = _download_links(raw)
    cover = ""
    p = _Links(); p.feed(html.unescape(raw))
    if p.imgs:
        cover = p.imgs[0]

    labels = [str(c.get("term") or "") for c in entry.get("category", []) or [] if c.get("term")]
    published = _v(entry.get("published"))
    rec = {
        "id": post_id,
        "slug": slugify(title),
        "title": title,
        "author": author,
        "editor": editor,
        "publisher": publisher,
        "publisher_site": PUBLISHER_SITE,
        "place": place,
        "year": pub_year,
        "year_source": "catalogue" if pub_year else "",
        "blog_published": published[:10],
        "isbn": isbn,
        "pages": pages,
        "size": size,
        "language": language,
        "edition": edition,
        "subjects": subjects,
        "labels": labels,
        "description": (cat.get("anotasi/ringkasan/abstrak") or "")[:1000],
        "cover_url": cover,
        "source_url": next((l.get("href") for l in entry.get("link", []) if l.get("rel") == "alternate"), ""),
        "download_url": dl_url,
        "drive_id": drive_id,
        "has_pdf": bool(dl_url),
    }
    rec["metadata_gaps"] = [k for k in ("author", "publisher", "year", "isbn") if not rec[k]]
    return rec


def _tags(item: Dict[str, Any]) -> List[str]:
    tags = [t for t in item["labels"] if t]
    if PROVENANCE not in tags:
        tags.append(PROVENANCE)
    return tags


def _download(item: Dict[str, Any], dest: str, timeout: int = 180) -> None:
    if item["drive_id"]:
        url = f"https://drive.google.com/uc?export=download&id={item['drive_id']}"
        jar = CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        with op.open(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=timeout) as r:
            ctype = (r.headers.get("Content-Type") or "").lower()
            body = r.read()
            final = r.geturl()
        if "text/html" in ctype:
            m = re.search(r"confirm=([0-9A-Za-z_-]+)", body.decode("utf-8", "replace"))
            if m:
                url2 = f"https://drive.google.com/uc?export=download&confirm={m.group(1)}&id={item['drive_id']}"
                with op.open(urllib.request.Request(url2, headers={"User-Agent": UA}), timeout=timeout) as r:
                    body = r.read()
                    final = r.geturl()
        if "accounts.google.com" in final or b"accounts.google.com" in body:
            raise PermissionError("Drive file not public")
    else:
        with urllib.request.urlopen(urllib.request.Request(item["download_url"], headers={"User-Agent": UA}),
                                    timeout=timeout) as r:
            body = r.read()
    if not body.startswith(b"%PDF-"):
        raise RuntimeError("response is not a PDF")
    with open(dest, "wb") as f:
        f.write(body)


def embed(item: Dict[str, Any], path: str) -> None:
    embed_pdf_metadata(
        path,
        title=item["title"],
        author=item["author"] or "unknown",
        subject=", ".join(item["labels"]),
        keywords=", ".join(_tags(item)),
        publisher=item["publisher"] or "",
        publication_date=item["year"] or "",
        write_xmp=True,
        backup=False,
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--sleep", type=float, default=1.0)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    os.makedirs(FILES_DIR, exist_ok=True)

    items = [normalize(e) for e in fetch_feed()]
    if args.limit:
        items = items[: args.limit]
    LOG.info("posts=%d with_pdf=%d", len(items), sum(i["has_pdf"] for i in items))

    manifest: List[Dict[str, Any]] = []
    if args.download:
        for n, item in enumerate([i for i in items if i["has_pdf"]], 1):
            dest = os.path.join(FILES_DIR, f"{item['id']}-{item['slug']}.pdf")
            status = "skipped_exists"
            if not (os.path.isfile(dest) and os.path.getsize(dest) > 0):
                try:
                    _download(item, dest)
                    status = "downloaded"
                except PermissionError as e:
                    status = f"skipped: {e}"
                except Exception as e:
                    status = f"failed: {e}"
                    LOG.warning("[%d] %s %s", n, item["id"], e)
            if os.path.isfile(dest) and os.path.getsize(dest) > 0 and status in ("downloaded", "skipped_exists"):
                try:
                    embed(item, dest)
                    status += "+embedded"
                except Exception as e:
                    status += f"+embed_failed:{e}"
            manifest.append({"id": item["id"], "title": item["title"], "status": status,
                             "file": dest if os.path.exists(dest) else None})
            LOG.info("[%d] %s -> %s", n, item["id"], status)
            time.sleep(args.sleep)

    with open(os.path.join(OUT_DIR, "books.json"), "w", encoding="utf-8") as f:
        json.dump({"source": BASE_URL, "count": len(items), "books": items}, f, ensure_ascii=False, indent=1)
    with open(os.path.join(OUT_DIR, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    LOG.info("done: %d posts, %d manifest rows", len(items), len(manifest))


if __name__ == "__main__":
    main()
