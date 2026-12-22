#!/usr/bin/env python3
"""Scrape antinomi.org/publikasi: parse every title page (full metadata), download only Open Access PDFs.

Rules: robots.txt allows /publikasi/ (Disallow /admin, /api/); paid titles (price shown, no Open Access badge)
are NOT downloaded - a gap is recorded instead. Never guess a field: missing stays None.
"""
import json, os, re, io, time, hashlib, html
import requests
from pypdf import PdfReader

UA = 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
HOME = 'https://antinomi.org'
OUT = 'output/antinomi'
os.makedirs(OUT + '/files', exist_ok=True)
os.makedirs(OUT + '/pages', exist_ok=True)
S = requests.Session()
S.headers['User-Agent'] = UA


def txt(s):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))).strip()


def get(url, **kw):
    for a in range(4):
        try:
            r = S.get(url, timeout=120, **kw)
            if r.status_code == 200:
                return r
            if r.status_code in (404, 403):
                return r
        except Exception:
            pass
        time.sleep(4 + 4 * a)
    return None


sm = get(HOME + '/sitemap.xml').text
slugs = [re.sub(r'.*/publikasi/([^/]+)/?$', r'\1', u) for u in re.findall(r'<loc>([^<]+)</loc>', sm)
         if re.match(r'https://antinomi.org/publikasi/[^/]+/?$', u)]
print('sitemap publikasi slugs:', len(slugs), flush=True)

rows = []
for slug in slugs:
    url = f'{HOME}/publikasi/{slug}/'
    r = get(url)
    time.sleep(1.0)
    if r is None or r.status_code != 200:
        rows.append({'slug': slug, 'url': url, 'error': f'HTTP {getattr(r, "status_code", None)}'})
        continue
    h = r.text
    open(f'{OUT}/pages/{slug}.html', 'w').write(h)
    rec = {'slug': slug, 'url': url}
    m = re.search(r'<h1[^>]*>(.*?)</h1>', h, re.S)
    rec['title'] = txt(m.group(1)) if m else None
    m = re.search(r'class="book-byline">(.*?)</p>', h, re.S)
    rec['author'] = txt(m.group(1)) if m else None
    m = re.search(r'class="book-access">(.*?)</span>', h, re.S)
    rec['access'] = txt(m.group(1)) if m else None
    m = re.search(r'<nav[^>]*>.*?Publikasi.*?</nav>|class="book-crumb[^"]*">(.*?)</', h, re.S)
    rec['kind'] = 'Ebook' if re.search(r'Publikasi\s*</a>\s*<span[^>]*>/</span>\s*<[^>]+>\s*Ebook|>Ebook<', h) else None
    m = re.search(r'class="book-description"[^>]*>(.*?)</section>', h, re.S)
    rec['description'] = txt(m.group(1)) if m else None
    for dt, dd in re.findall(r'<dt>(.*?)</dt>\s*<dd>(.*?)</dd>', h, re.S):
        rec.setdefault('fields', {})[txt(dt)] = txt(dd)
    m = re.search(r'<meta name="description" content="([^"]*)"', h)
    rec['meta_description'] = html.unescape(m.group(1)) if m else None
    rec['price'] = re.findall(r'Rp\s?[\d\.]+', txt(re.sub(r'class="book-access".*', '', h[:0])))  # placeholder, filled from list
    rec['download_href'] = (re.search(r'href="(/publikasi/[^"]+/download/)"', h) or [None, None])[1]
    rows.append(rec)

# price info lives on the listing cards
lst = get(HOME + '/publikasi/').text
priced = {}
for m in re.finditer(r'href="/publikasi/([^"/]+)/?"[^>]*>(.*?)</a>', lst, re.S):
    card = txt(m.group(2))
    p = re.findall(r'Rp\s?[\d\.]+', card)
    if p:
        priced[m.group(1)] = p
for rec in rows:
    rec['price'] = priced.get(rec['slug'])

man = {}
for rec in rows:
    if rec.get('error') or rec.get('access') != 'Open Access' or not rec.get('download_href'):
        rec['download'] = {'status': 'not-downloaded', 'reason': rec.get('error') or f"access={rec.get('access')} price={rec.get('price')} href={rec.get('download_href')}"}
        continue
    fn = f"{OUT}/files/{rec['slug']}.pdf"
    r = get(HOME + rec['download_href'])
    time.sleep(1.5)
    d = {'status': 'fail'}
    if r is not None and r.status_code == 200 and r.content[:5] == b'%PDF-':
        open(fn, 'wb').write(r.content)
        try:
            pr = PdfReader(io.BytesIO(r.content))
            d = {'status': 'ok', 'file': fn, 'bytes': len(r.content), 'pages': len(pr.pages),
                 'sha256': hashlib.sha256(r.content).hexdigest(),
                 'pdf_meta': {k: str(v) for k, v in (pr.metadata or {}).items()}}
        except Exception as e:
            d = {'status': 'pdf-parse-fail', 'error': str(e)[:80]}
    else:
        d['error'] = f'HTTP {getattr(r, "status_code", None)} {getattr(r, "headers", {}).get("content-type", "")}'
    rec['download'] = d
    print(d['status'], rec['slug'], d.get('pages'), d.get('bytes'), flush=True)

json.dump(rows, open(OUT + '/books.json', 'w'), ensure_ascii=False, indent=1)
import collections
print('DONE', dict(collections.Counter(r['download']['status'] for r in rows)))
