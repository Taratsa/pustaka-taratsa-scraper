"""Build EPUB 3 files from marxists.org/indonesia single-article HTML pages.

Dependency-free (stdlib + requests). For each article:
  - fetch the page, decode with its declared charset (windows-1252 fallback)
  - title from <h1>/<title>, author and year from <h2> "Author (YYYY)"
  - source URL kept as dc:source; the page's "Sumber:" line kept in description
  - publisher is NOT guessed; left out of the OPF when the page gives none
  - writes output/marxists_id/epub/<slug>.epub with OPF metadata embedded
"""
import html, json, os, re, sys, uuid, zipfile
from html.parser import HTMLParser
from xml.sax.saxutils import escape
import requests

OUT = 'output/marxists_id'
EPUB_DIR = os.path.join(OUT, 'epub')
ALLOWED = {'p','h1','h2','h3','h4','em','strong','i','b','ol','ul','li','blockquote','br','hr','span','div','sup','sub','table','tr','td','th','thead','tbody'}
VOID = {'br','hr'}


class Clean(HTMLParser):
    """Rebuild body HTML as well-formed XHTML using only ALLOWED tags."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []; self.stack = []; self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ('script','style'): self.skip += 1; return
        if self.skip or tag not in ALLOWED: return
        if tag in VOID: self.out.append(f'<{tag}/>'); return
        self.out.append(f'<{tag}>'); self.stack.append(tag)
    def handle_endtag(self, tag):
        if tag in ('script','style'): self.skip = max(0, self.skip-1); return
        if self.skip or tag not in ALLOWED or tag in VOID: return
        if tag in self.stack:
            while self.stack:
                t = self.stack.pop(); self.out.append(f'</{t}>')
                if t == tag: break
    def handle_data(self, data):
        if not self.skip: self.out.append(escape(data))
    def close_all(self):
        while self.stack: self.out.append(f'</{self.stack.pop()}>')
        return ''.join(self.out)


def decode(resp):
    m = re.search(rb'charset=["\']?([A-Za-z0-9_-]+)', resp.content[:4000])
    enc = m.group(1).decode() if m else 'windows-1252'
    try:
        return resp.content.decode(enc, 'strict')
    except (UnicodeDecodeError, LookupError):
        return resp.content.decode('windows-1252', 'replace')


def parse(page, url):
    body = re.search(r'<body[^>]*>(.*)</body>', page, re.S | re.I)
    body = body.group(1) if body else page
    h1 = re.search(r'<h1[^>]*>(.*?)</h1>', body, re.S | re.I)
    h2 = re.search(r'<h2[^>]*>(.*?)</h2>', body, re.S | re.I)
    title_tag = re.search(r'<title[^>]*>(.*?)</title>', page, re.S | re.I)
    h1t = html.unescape(re.sub(r'<[^>]+>', '', h1.group(1))).strip() if h1 else ''
    h2t = html.unescape(re.sub(r'<[^>]+>', ' ', h2.group(1))).strip() if h2 else ''
    h2t = re.sub(r'\s+', ' ', h2t)
    # Year: first plausible 4-digit year anywhere in the credit line.
    ym = re.search(r'\b(1[89]\d{2}|20\d{2})\b', h2t)
    year = ym.group(1) if ym else ''
    # Creator: text before the first "(", only when it looks like a person name.
    # Organisational credits ("Pesan Politbiro ...", "Depagitprop ...", "Statemen ...")
    # and bare dates are NOT creators; they stay in the description.
    head = re.split(r'\s*\(', h2t, maxsplit=1)[0].strip(' ,')
    org = re.search(r'(Politbiro|Depagitprop|Sekretariat|Biro|Pesan|Statemen|CC\s*PKI|CCPKI|Yayasan|Partai|Redaksi|Panitia)', head, re.I)
    looks_person = bool(head) and not org and not re.match(r'^(\d|January|Februari|Februari|Maret|April|Mei|Juni|Juli|Agustus|September|Oktober|November|Desember)', head, re.I) and len(head) <= 60
    author = head if looks_person else ''
    if not looks_person and h2t and not year:
        author = ''
    tt = html.unescape(re.sub(r'<[^>]+>', '', title_tag.group(1))).strip() if title_tag else ''
    src = re.search(r'<strong>\s*Sumber:?\s*</strong>\s*(.*?)</p>', body, re.S | re.I)
    source_line = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', '', src.group(1)))).strip() if src else ''
    c = Clean(); c.feed(body)
    content = c.close_all()
    return {'h1': h1t, 'author': author, 'year': year, 'title_tag': tt, 'source_line': source_line,
            'url': url, 'content': content}


def xhtml(title, inner):
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="id">\n'
            f'<head><meta charset="utf-8"/><title>{escape(title)}</title>'
            '<link rel="stylesheet" type="text/css" href="../style.css"/></head>\n'
            f'<body>{inner}</body></html>\n')


def build(rec, slug):
    title = rec['h1'] or rec['title_tag'] or slug
    author = rec['author'] or ''
    year = rec['year']
    os.makedirs(EPUB_DIR, exist_ok=True)
    path = os.path.join(EPUB_DIR, slug + '.epub')
    ident = 'urn:uuid:' + str(uuid.uuid5(uuid.NAMESPACE_URL, rec['url']))
    desc = f"Sumber: {rec['source_line']}" if rec['source_line'] else ''
    desc = (desc + ' | ' if desc else '') + f"Source: {rec['url']}"
    meta = [f'<dc:identifier id="bookid">{ident}</dc:identifier>',
            f'<dc:title>{escape(title)}</dc:title>',
            '<dc:language>id</dc:language>',
            f'<dc:source>{escape(rec["url"])}</dc:source>',
            f'<dc:description>{escape(desc)}</dc:description>',
            '<dc:rights>Publicly available; source publishes for free access. Recorded as the operator stated basis: fair use.</dc:rights>']
    if author: meta.append(f'<dc:creator>{escape(author)}</dc:creator>')
    if year: meta.append(f'<dc:date>{year}</dc:date>')
    opf = ('<?xml version="1.0" encoding="utf-8"?>\n'
           '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">\n'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n' + '\n'.join(meta) +
           '\n<meta property="dcterms:modified">2026-11-22T00:00:00Z</meta>\n</metadata>\n'
           '<manifest>\n'
           '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>\n'
           '<item id="css" href="style.css" media-type="text/css"/>\n'
           '<item id="c1" href="text/chapter1.xhtml" media-type="application/xhtml+xml"/>\n'
           '</manifest>\n<spine><itemref idref="c1"/></spine>\n</package>\n')
    nav = xhtml(title, f'<nav epub:type="toc" xmlns:epub="http://www.idpf.org/2007/ops"><ol><li><a href="text/chapter1.xhtml">{escape(title)}</a></li></ol></nav>')
    container = ('<?xml version="1.0" encoding="utf-8"?>\n'
                 '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                 '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
    css = 'body{font-family:serif;line-height:1.5;margin:5%}h1{font-size:1.4em}h2{font-size:1.1em}'
    chapter = xhtml(title, f'<h1>{escape(title)}</h1>' + (f'<p><em>{escape(author)}{" ("+year+")" if year else ""}</em></p>' if author else '') + rec['content'])
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr(zipfile.ZipInfo('mimetype'), 'application/epub+zip', compress_type=zipfile.ZIP_STORED)
        z.writestr('META-INF/container.xml', container)
        z.writestr('OEBPS/content.opf', opf)
        z.writestr('OEBPS/nav.xhtml', nav)
        z.writestr('OEBPS/style.css', css)
        z.writestr('OEBPS/text/chapter1.xhtml', chapter)
    return path, {'title': title, 'author': author, 'year': year, 'source': rec['url'], 'source_line': rec['source_line'], 'file': path}


if __name__ == '__main__':
    rows = json.load(open(os.path.join(OUT, 'missing.json')))
    targets = [r for r in rows if r['kind'] == 'html']
    s = requests.Session(); s.headers['User-Agent'] = 'Mozilla/5.0 (compatible; Hermes-Scraper/1.0)'
    built = []; failed = []
    for r in targets:
        slug = re.sub(r'[^a-z0-9]+', '-', r['title'].lower()).strip('-')[:90]
        try:
            resp = s.get(r['url'], timeout=90); resp.raise_for_status()
            rec = parse(decode(resp), r['url'])
            if len(rec['content']) < 200: raise ValueError('content too short')
            path, info = build(rec, slug)
            info['index_title'] = r['title']
            built.append(info)
            print('built', slug, '|', info['author'][:30], '|', info['year'], flush=True)
        except Exception as e:
            failed.append({'title': r['title'], 'url': r['url'], 'error': str(e)[:200]})
            print('FAIL', r['title'][:50], e, flush=True)
    json.dump({'built': built, 'failed': failed}, open(os.path.join(OUT, 'build_result.json'), 'w'), ensure_ascii=False, indent=1)
    print('built', len(built), 'failed', len(failed))
