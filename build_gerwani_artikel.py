#!/usr/bin/env python3
"""Build EPUBs for the two readable articles on gerwani.logosid.app/artikel.

Only articles whose full text could be fetched from the original publisher
page are included. Source credit is kept; no rights are claimed on the text.
Output: output/gerwani_artikel/{epubs/, books_manifest.json}
"""
from __future__ import annotations

import html
import json
import os
import re
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output", "gerwani_artikel")
EPUBS = os.path.join(OUT, "epubs")
SCRATCH = "/home/xx/.hermes/cache/scratch/gerwani"

ARTICLES = [
    {
        "key": "tribunal",
        "id": "gerwani-artikel-atikah-djamilah",
        "title": "Pelecehan seksual terhadap Gerwani: Kisah Atikah – Djamilah dan Djemilah",
        "author": "Saskia Wieringa",
        "publisher": "IPT 1965",
        "lang": "ind",
        "date": "2015-08-22",
        "source": "https://www.tribunal1965.org/pelecehan-seksual-terhadap-gerwani-kisah-atikah-djamilah-dan-djemilah/",
        "via": "Tribunal 1965 (dipublikasikan ulang; sumber asli: IPT 1965)",
        "pdf_is_original": False,
    },
    {
        "key": "chariot",
        "id": "gerwani-artikel-womens-rights-1950s",
        "title": ("Women's Rights in Indonesia in the 1950s: The Progression and Stagnation "
                  "of the Government's Actions, and the Effects of Class, Race, and Feminism "
                  "within the Women's Rights Movement"),
        "author": "Jessica Rijs",
        "publisher": "Chariot Journal",
        "lang": "en",
        "date": "2022-10-16",
        "source": ("https://chariotjournal.wordpress.com/2022/10/16/womens-rights-in-indonesia-in-the-1950s-"
                   "the-progression-and-stagnation-of-the-governments-actions-and-the-effects-of-class-race-"
                   "and-feminism-within-the-womens-rights-mov/"),
        "via": "Chariot Journal",
        "pdf_is_original": False,
    },
]

CSS = """body{font-family:serif;line-height:1.5;margin:5%;}
h1{font-size:1.6em;margin-bottom:.2em}
.meta{color:#555;font-size:.9em;margin-bottom:1.2em}
p{text-align:justify;margin:0 0 .8em 0}
.colophon{font-size:.85em;color:#555;margin-top:2em;border-top:1px solid #ccc;padding-top:.6em}
"""


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def xhtml(title: str, lang: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE html>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
        f'xml:lang="{lang}" lang="{lang}">'
        f'<head><meta charset="utf-8"/><title>{esc(title)}</title>'
        '<link rel="stylesheet" type="text/css" href="style.css"/></head>'
        f'<body>{body}</body></html>'
    )


def load_paragraphs(key: str) -> list[str]:
    raw = open(os.path.join(SCRATCH, key + ".txt"), encoding="utf-8").read()
    return [p.strip() for p in raw.split("\n\n") if p.strip()]


def build(a: dict) -> dict:
    paras = load_paragraphs(a["key"])
    body = (
        f'<h1>{esc(a["title"])}</h1>'
        f'<p class="meta">{esc(a["author"])} · {esc(a["publisher"])} · {esc(a["date"])}</p>'
        + "".join(f"<p>{esc(p)}</p>" for p in paras)
        + f'<div class="colophon"><p>Sumber: <a href="{esc(a["source"])}">{esc(a["source"])}</a></p>'
          f'<p>Teks dikutip dari {esc(a["via"])}. Hak cipta pada penulis dan penerbit asli. '
          'Arsip daring Pustaka Taratsa.</p></div>'
    )
    opf = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="{a["lang"]}">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="bookid">{esc(a["source"])}</dc:identifier>'
        f'<dc:title>{esc(a["title"])}</dc:title>'
        f'<dc:creator>{esc(a["author"])}</dc:creator>'
        f'<dc:publisher>{esc(a["publisher"])}</dc:publisher>'
        f'<dc:date>{a["date"]}</dc:date>'
        f'<dc:language>{a["lang"]}</dc:language>'
        f'<dc:source>{esc(a["source"])}</dc:source>'
        '<dc:subject>Gerwani</dc:subject><dc:subject>Sejarah 1965</dc:subject>'
        '<dc:rights>Hak cipta pada penulis dan penerbit asli</dc:rights>'
        '<meta property="dcterms:modified">2026-11-28T00:00:00Z</meta>'
        '<meta name="generator" content="pustaka-taratsa-scraper"/>'
        '</metadata><manifest>'
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
        '<item id="css" href="style.css" media-type="text/css"/>'
        '<item id="text" href="text.xhtml" media-type="application/xhtml+xml"/>'
        '</manifest><spine toc="ncx"><itemref idref="text"/></spine></package>'
    )
    nav = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
        '<head><title>Daftar Isi</title></head><body>'
        '<nav epub:type="toc"><ol>'
        f'<li><a href="text.xhtml">{esc(a["title"])}</a></li></ol></nav></body></html>'
    )
    ncx = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        f'<head><meta name="dtb:uid" content="{esc(a["source"])}"/><meta name="dtb:depth" content="1"/>'
        '<meta name="dtb:totalPageCount" content="0"/><meta name="dtb:maxPageNumber" content="0"/></head>'
        f'<docTitle><text>{esc(a["title"])}</text></docTitle><navMap>'
        f'<navPoint id="np1" playOrder="1"><navLabel><text>{esc(a["title"])}</text></navLabel>'
        '<content src="text.xhtml"/></navPoint></navMap></ncx>'
    )
    os.makedirs(EPUBS, exist_ok=True)
    fname = f'{a["id"]}.epub'
    path = os.path.join(EPUBS, fname)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0" encoding="UTF-8"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                   '</rootfiles></container>', compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/content.opf", opf, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/nav.xhtml", nav, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/toc.ncx", ncx, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/style.css", CSS, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/text.xhtml", xhtml(a["title"], a["lang"], body), compress_type=zipfile.ZIP_DEFLATED)
    return {"id": a["id"], "title": a["title"], "author": a["author"], "publisher": a["publisher"],
            "date": a["date"], "language": a["lang"], "source": a["source"], "file": path,
            "words": sum(len(p.split()) for p in paras), "bytes": os.path.getsize(path)}


def main() -> None:
    rows = [build(a) for a in ARTICLES]
    json.dump(rows, open(os.path.join(OUT, "books_manifest.json"), "w"), ensure_ascii=False, indent=1)
    for r in rows:
        with zipfile.ZipFile(r["file"]) as z:
            assert z.namelist()[0] == "mimetype"
            import lxml.etree as ET
            ET.fromstring(z.read("OEBPS/content.opf"))
            ET.fromstring(z.read("OEBPS/text.xhtml"))
        print(f'{r["id"]}: {r["words"]} words, {r["bytes"]//1024} KB, ok')


if __name__ == "__main__":
    main()
