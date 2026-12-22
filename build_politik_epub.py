#!/usr/bin/env python3
"""Build the 'Politik' (Tan Malaka, 1945) EPUB from marxists.org."""
from __future__ import annotations

import html
import re
from pathlib import Path

from ebooklib import epub

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "marxists_gaps"
SRC = OUT / "politik.html"
DEST = OUT / "Politik_Tan_Malaka_1945.epub"
SOURCE_URL = "https://www.marxists.org/indonesia/archive/malaka/1945-Politik.htm"

CSS = """
body { font-family: Georgia, serif; line-height: 1.55; margin: 1.2em; }
h1 { font-size: 1.6em; margin-bottom: .2em; }
h2 { font-size: 1.1em; font-weight: normal; color: #444; margin-top: 0; }
h3 { font-size: 1.15em; margin-top: 1.6em; }
p { text-align: justify; text-indent: 1.2em; margin: .5em 0; }
p.first { text-indent: 0; }
.meta { font-size: .9em; color: #555; border-top: 1px solid #ccc; margin-top: 2em; padding-top: .8em; }
"""


def clean(fragment: str) -> str:
    fragment = re.sub(r"<script.*?</script>|<style.*?</style>", " ", fragment, flags=re.S | re.I)
    return fragment


def main() -> int:
    raw = SRC.read_text(encoding="utf-8", errors="replace")
    raw = clean(raw)
    body = re.search(r"<body[^>]*>(.*?)</body>", raw, re.S | re.I)
    raw = body.group(1) if body else raw
    # Drop the site navigation/footer tables that wrap the text.
    raw = re.sub(r"<table[^>]*>.*?</table>", " ", raw, flags=re.S | re.I)

    title = "Politik"
    author = "Tan Malaka"

    # Split on h3 headings into chapters.
    parts = re.split(r"<h3[^>]*>(.*?)</h3>", raw, flags=re.S | re.I)
    intro_html = parts[0]
    chapters = []
    for i in range(1, len(parts), 2):
        heading = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", parts[i]))).strip()
        content = parts[i + 1] if i + 1 < len(parts) else ""
        chapters.append((heading, content))
    if not chapters:
        chapters = [("Politik", intro_html)]
        intro_html = ""

    book = epub.EpubBook()
    book.set_identifier("marxists-id-politik-1945")
    book.set_title(title)
    book.set_language("id")
    book.add_author(author)
    book.add_metadata("DC", "publisher", "Marjin Kiri")
    book.add_metadata("DC", "date", "1945-11-24")
    book.add_metadata("DC", "description",
                      "Ditulis oleh Tan Malaka di Surabaya, 24 November 1945. "
                      "Teks diambil dari buku Merdeka 100% (Marjin Kiri, 2005) dengan izin penerbit; "
                      "digitalisasi oleh Marxists Internet Archive. "
                      f"Sumber: {SOURCE_URL}")
    for subj in ("Tan Malaka", "Politik", "Revolusi Indonesia", "1945", "Marxisme"):
        book.add_metadata("DC", "subject", subj)

    style = epub.EpubItem(uid="style", file_name="style/main.css",
                          media_type="text/css", content=CSS)
    book.add_item(style)

    spine = ["nav"]
    toc = []
    all_chapters = []
    if intro_html.strip():
        c = epub.EpubHtml(title="Halaman Judul", file_name="intro.xhtml", lang="id")
        c.content = intro_html
        c.add_item(style)
        all_chapters.append(c)
        spine.append(c)
        toc.append(c)
    for n, (heading, content) in enumerate(chapters, 1):
        c = epub.EpubHtml(title=heading or f"Bagian {n}", file_name=f"ch{n:02d}.xhtml", lang="id")
        c.content = f"<h3>{html.escape(heading)}</h3>{content}"
        c.add_item(style)
        all_chapters.append(c)
        spine.append(c)
        toc.append(c)
    for c in all_chapters:
        book.add_item(c)

    book.toc = tuple(toc)
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = spine
    epub.write_epub(str(DEST), book)
    print("wrote", DEST, DEST.stat().st_size, "bytes;", len(chapters), "chapters")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
