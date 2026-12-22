"""Build one EPUB 3 per OnnoWiki article from output/onnocenter/pages/*.json.

Metadata written to content.opf (Dublin Core):
  dc:identifier   urn:uuid:<uuid5 of urn:onnocenter:pageid:N> (bookid), plus the urn:onnocenter id
  dc:title        article title (displaytitle, markup stripped)
  dc:creator      distinct wiki editors, joined by ", " (MediaWiki user names)
  dc:date         article creation date (oldest revision, YYYY-MM-DD)
  dc:language     "id"
  dc:publisher    "OnnoWiki (onnocenter.or.id)"
  dc:source       canonical article URL
  dc:rights       the wiki states no license; recorded as such
  dc:subject      one element per wiki category
  dc:description  first ~400 chars of plain text
  dcterms:modified  last revision timestamp

Writes output/onnocenter/epub/<pageid>-<slug>.epub and
output/onnocenter/books_manifest.json (rows compatible with upload_sea.load_catalog).
"""

import glob
import html as htmllib
import json
import os
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from xml.sax.saxutils import escape

from pustaka.io import slugify

OUT = "output/onnocenter"
EPUB_DIR = os.path.join(OUT, "epub")
MANIFEST = os.path.join(OUT, "books_manifest.json")
SITE = "https://onnocenter.or.id"
PUBLISHER = "Taratsa"
LANG = "id"
AUTHOR = "Onno Widodo Purbo"
RIGHTS = "No license stated on the source wiki (onnocenter.or.id); content reproduced as published there."
VOID = {"br", "hr", "img", "meta", "link", "input", "col", "wbr"}
DROP = {"script", "style", "noscript"}
# MediaWiki decorations that carry no article content.
NOISE_CLASSES = {"mw-editsection", "mw-editsection-bracket", "printfooter",
                 "catlinks", "noprint", "mw-empty-elt", "toc", "navbox-styles"}
_IP = re.compile(r"^(\d{1,3}\.){3}\d{1,3}$|^[0-9a-fA-F:]+:[0-9a-fA-F:]+$")
_ATTR_NAME = re.compile(r"[A-Za-z_:][-A-Za-z0-9_:.]*")


class Xhtml(HTMLParser):
    """Re-emit MediaWiki body HTML as well-formed XHTML (EPUB content document)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.stack = [], []
        self.skip_depth = 0  # >0 while inside a noise/script subtree

    def _is_noise(self, tag, attrs):
        if tag in DROP:
            return True
        cls = dict(attrs).get("class") or ""
        return any(c in NOISE_CLASSES for c in cls.split())

    def handle_starttag(self, tag, attrs):
        if self.skip_depth:
            if tag not in VOID:
                self.skip_depth += 1
            return
        if self._is_noise(tag, attrs) and tag not in VOID:
            self.skip_depth = 1
            return
        if tag in VOID:
            self.out.append(f"<{tag}/>")
            return
        parts = []
        for k, v in attrs:
            if v is None or not _ATTR_NAME.fullmatch(k):
                continue
            if k == "href" and v.startswith("/"):
                v = SITE + v
            parts.append(f' {k}="{escape(v, {chr(34): "&quot;"})}"')
        self.out.append(f"<{tag}{''.join(parts)}>")
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if self.skip_depth:
            if tag not in VOID:
                self.skip_depth -= 1
            return
        if tag in VOID or tag not in self.stack:
            return
        while self.stack:
            t = self.stack.pop()
            self.out.append(f"</{t}>")
            if t == tag:
                break

    def handle_data(self, data):
        if not self.skip_depth:
            self.out.append(escape(data))

    def result(self) -> str:
        while self.stack:
            self.out.append(f"</{self.stack.pop()}>")
        return "".join(self.out)


def to_xhtml(body: str) -> str:
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    p = Xhtml()
    p.feed(body)
    p.close()
    return p.result()


def plain_text(body: str) -> str:
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", body, flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", htmllib.unescape(t)).strip()


def attr(v: str) -> str:
    """Escape a value for use inside a double-quoted XML attribute."""
    return escape(v, {'"': "&quot;"})


def is_wellformed(doc: str) -> bool:
    try:
        ET.fromstring(doc.encode("utf-8"))
        return True
    except ET.ParseError:
        return False


def build(rec: dict) -> dict:
    pageid = rec["pageid"]
    title = htmllib.unescape(re.sub(r"<[^>]+>", "", rec.get("displaytitle") or rec["title"])).strip() or rec["title"]
    # Anonymous MediaWiki editors appear as raw IP addresses; those are personal
    # data and must not be published as dc:creator.
    editors = [u for u in (rec.get("contributors") or []) if not _IP.match(u)]
    # Per owner instruction: every EPUB credits the wiki author by name.
    creators = AUTHOR
    # Pages whose revision rows are missing server-side (revisions=[] but a
    # lastrevid exists) fall back to the page "touched" stamp, recorded in
    # the rec by fetch_one when no revision is available.
    created = (rec.get("created") or rec.get("last_edit") or rec.get("touched") or "")[:10]
    last_edit = rec.get("last_edit") or rec.get("touched") or ""
    text = plain_text(rec["html"])
    description = text if len(text) <= 400 else text[:400].rsplit(" ", 1)[0]
    cats = rec.get("categories") or []
    ident = f"urn:onnocenter:pageid:{pageid}"
    book_uuid = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, ident)}"

    body = to_xhtml(rec["html"])
    if not is_wellformed(f"<html xmlns='http://www.w3.org/1999/xhtml'><body>{body}</body></html>"):
        body = f"<p>{escape(text)}</p>"  # never ship malformed XHTML

    fields = [
        f'<dc:identifier id="bookid">{book_uuid}</dc:identifier>',
        f"<dc:identifier>{escape(ident)}</dc:identifier>",
        f"<dc:title>{escape(title)}</dc:title>",
        f"<dc:creator>{escape(creators)}</dc:creator>",
        f"<dc:language>{LANG}</dc:language>",
        f"<dc:publisher>{escape(PUBLISHER)}</dc:publisher>",
        f"<dc:source>{escape(rec['url'])}</dc:source>",
        f"<dc:rights>{escape(RIGHTS)}</dc:rights>",
    ]
    if created:
        fields.append(f"<dc:date>{created}</dc:date>")
    if description:
        fields.append(f"<dc:description>{escape(description)}</dc:description>")
    fields += [f"<dc:subject>{escape(c)}</dc:subject>" for c in cats]
    modified = (last_edit[:19] + "Z") if last_edit else "1970-01-01T00:00:00Z"
    field_xml = "\n    ".join(fields)

    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="{LANG}">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    {field_xml}
    <meta property="dcterms:modified">{modified}</meta>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="content" href="content.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine>
    <itemref idref="content"/>
  </spine>
</package>
"""
    nav = f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{LANG}">
<head><meta charset="utf-8"/><title>{escape(title)}</title></head>
<body><nav epub:type="toc"><ol><li><a href="content.xhtml">{escape(title)}</a></li></ol></nav></body>
</html>
"""
    content = f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{LANG}">
<head><meta charset="utf-8"/><title>{escape(title)}</title></head>
<body>
<h1>{escape(title)}</h1>
<p class="source">Sumber: <a href="{attr(rec['url'])}">{escape(rec['url'])}</a></p>
{body}
</body>
</html>
"""
    container = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>
"""
    for doc_name, doc in (("opf", opf), ("nav", nav), ("content", content)):
        if not is_wellformed(doc):
            raise ValueError(f"{doc_name} not well-formed for pageid {pageid}")

    slug = slugify(title, max_len=70) or "article"
    os.makedirs(EPUB_DIR, exist_ok=True)
    path = os.path.join(EPUB_DIR, f"{pageid}-{slug}.epub")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/content.opf", opf, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/nav.xhtml", nav, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/content.xhtml", content, compress_type=zipfile.ZIP_DEFLATED)

    return {
        "pageid": pageid,
        "slug": f"onno-{pageid}",
        "title": title,
        "author": creators,
        "publisher": PUBLISHER,
        "publication_date": created,
        "source_url": rec["url"],
        "categories": cats,
        "text_chars": len(text),
        "file_path": path,
    }


def main() -> int:
    rows, errors = [], []
    files = sorted(glob.glob(os.path.join(OUT, "pages", "*.json")))
    for fp in files:
        with open(fp, encoding="utf-8") as f:
            rec = json.load(f)
        try:
            rows.append(build(rec))
        except Exception as e:  # keep going, report at end
            errors.append((rec.get("pageid"), str(e)))
    with open(MANIFEST, "w", encoding="utf-8") as f:
        json.dump({"books": rows}, f, ensure_ascii=False, indent=1)
    print(f"built {len(rows)} epubs from {len(files)} pages; errors={len(errors)}")
    for e in errors[:10]:
        print("  ERR", e)
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
