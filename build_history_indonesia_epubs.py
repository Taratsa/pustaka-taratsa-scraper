#!/usr/bin/env python3
"""Build EPUBs for the three marxists.org /history/indonesia/ essays that
Langka's source URLs point at and Pustaka does not hold.

The existing marxists_indones builder only covers /indonesia/indones/, so these
three English-language pages were missed. Layout mirrors that builder: one
chapter, page text cleaned of site chrome, dc:source = page URL.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from bs4.element import Comment
from ebooklib import epub

OUT = Path("output/langka_similar/marxists_html")
OUT.mkdir(parents=True, exist_ok=True)
UA = "PustakaTaratsa-Archiver/1.0 (+https://pustaka.taratsa.id; non-commercial digital library)"

PAGES = [
    {"url": "https://www.marxists.org/history/indonesia/1924-SemaoenSpeech.htm",
     "title": "Speech at 5th Congress of the Comintern (1924)", "author": "Semaoen",
     "year": "1924", "date": "1924-06-25"},
    {"url": "https://www.marxists.org/history/indonesia/1925-Imperialism.htm",
     "title": "International Imperialism and the Communist Party of Indonesia (1925)",
     "author": "Semaoen", "year": "1925", "date": "1925-01-01"},
    {"url": "https://www.marxists.org/history/indonesia/1925-MisbachIslamism.html",
     "title": "Islamism and Communism (1925)", "author": "Haji Misbach",
     "year": "1925", "date": "1925-01-01"},
]

DROP = ["script", "style", "nav", "header", "footer", "link", "meta"]


def clean(page_url: str, raw: str) -> str:
    soup = BeautifulSoup(raw, "html.parser")
    body = soup.find("body") or soup
    for sel in DROP:
        for el in body.find_all(sel):
            el.decompose()
    for c in body.find_all(string=lambda t: isinstance(t, Comment)):
        c.extract()
    for a in body.find_all("a"):
        img = a.find("img")
        if img and "banner" in (img.get("src") or ""):
            a.decompose()
    for p in body.find_all("p", class_="footer"):
        prev = p.find_previous_sibling("hr")
        if prev is not None:
            prev.decompose()
        p.decompose()
    for hr in body.find_all("hr"):
        hr.decompose()
    for p in body.find_all("p"):
        if not p.get_text(strip=True) and not p.find("img"):
            p.decompose()
    base_dir = page_url.rsplit("/", 1)[0] + "/"
    for a in body.find_all("a", href=True):
        h = a["href"].strip()
        if h.startswith(("mailto:", "#", "javascript:")):
            continue
        if not h.startswith(("http://", "https://")):
            from urllib.parse import urljoin
            a["href"] = urljoin(base_dir, h)
    return "\n".join(str(c).strip() for c in body.children if str(c).strip()
                     and str(c).strip() not in ("<br/>", "<br>"))


def slug(s: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"\s+", "-", re.sub(r"[^\w\s-]", "", s)).lower())[:80]


def build(entry: dict, s: requests.Session) -> tuple[Path, int]:
    r = s.get(entry["url"], timeout=90)
    r.raise_for_status()
    html = clean(entry["url"], r.text)
    book = epub.EpubBook()
    book.set_identifier(entry["url"])
    book.set_title(entry["title"])
    book.set_language("eng")
    book.add_author(entry["author"])
    book.add_metadata("DC", "publisher", "Marxists Internet Archive")
    book.add_metadata("DC", "date", entry["date"])
    book.add_metadata("DC", "source", entry["url"])
    book.add_metadata("DC", "rights", "Teks sumber Marxists Internet Archive; hak cipta pada penulis/penerjemah")
    ch = epub.EpubHtml(title=entry["title"], file_name="ch1.xhtml", lang="eng")
    ch.content = f"<h1>{entry['title']}</h1>{html}"
    book.add_item(ch)
    book.toc = (ch,)
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ["nav", ch]
    target = OUT / (slug(entry["title"]) + ".epub")
    epub.write_epub(str(target), book, {})
    words = len(re.sub(r"<[^>]+>", " ", html).split())
    return target, words


def main() -> None:
    s = requests.Session()
    s.headers["User-Agent"] = UA
    rows = []
    for e in PAGES:
        path, words = build(e, s)
        row = dict(e, file=str(path), bytes=path.stat().st_size, words=words)
        rows.append(row)
        print(f"{e['title']} -> {path.name} {row['bytes']} bytes, {words} words", flush=True)
        time.sleep(1.0)
    (OUT / "manifest.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
