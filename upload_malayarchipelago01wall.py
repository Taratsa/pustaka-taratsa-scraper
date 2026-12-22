#!/usr/bin/env python3
"""Embed item-record metadata into the archive.org EPUB, check dupes, upload, verify."""
import html, json, re, sys, time, zipfile, unicodedata
from pathlib import Path
import requests
from lxml import etree

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
SRC = ROOT / 'output/archive_malayarchipelago01wall/malayarchipelago01wall.epub'
DST = ROOT / 'output/archive_malayarchipelago01wall/upload_malayarchipelago01wall.epub'
OUT = ROOT / 'output/archive_malayarchipelago01wall'
LOG = OUT / 'upload_log.jsonl'
BASE = 'https://pustaka.taratsa.id'
ITEM = 'https://archive.org/details/malayarchipelago01wall'
TITLE = 'The Malay Archipelago: the land of the orang-utan, and the bird of paradise. A narrative of travel, with studies of man and nature'
AUTHOR = 'Wallace, Alfred Russel'
PUBLISHER = 'Macmillan and Co'
DATE = '1869-01-01'
LANG = 'eng'
RIGHTS = 'Public domain (BHL: no longer under copyright protection). Scanned by Natural History Museum Library, London; digitised via Biodiversity Heritage Library / Internet Archive.'
DESC = ('Volume 1 of 2. Alfred Russel Wallace, The Malay Archipelago (London: Macmillan and Co, 1869). '
        'Source item: ' + ITEM + '. Digitised by Natural History Museum Library, London; Darwin Library; Biodiversity Heritage Library. '
        'Public domain per Internet Archive / BHL.')
NS_DC = 'http://purl.org/dc/elements/1.1/'
NS_OPF = 'http://www.idpf.org/2007/opf'

def fold(v):
    v = html.unescape(v)
    v = v.translate(str.maketrans({'–':'-','—':'-','‘':"'",'’':"'",'“':'"','”':'"'}))
    return unicodedata.normalize('NFKD', v).encode('ascii','ignore').decode()

def build():
    zin = zipfile.ZipFile(SRC)
    with zipfile.ZipFile(DST, 'w') as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == 'mimetype':
                zout.writestr(zipfile.ZipInfo('mimetype'), data, compress_type=zipfile.ZIP_STORED)
                continue
            if info.filename == 'EPUB/content.opf':
                root = etree.fromstring(data)
                md = root.find(f'{{{NS_OPF}}}metadata')
                def add(tag, text, **attrs):
                    el = etree.SubElement(md, f'{{{NS_DC}}}{tag}')
                    el.text = text
                    for k, v in attrs.items(): el.set(k, v)
                add('title', fold(TITLE))
                add('creator', fold(AUTHOR))
                add('publisher', fold(PUBLISHER))
                add('date', DATE)
                add('language', LANG)
                add('rights', fold(RIGHTS))
                add('description', fold(DESC))
                add('source', ITEM)
                data = etree.tostring(root, xml_declaration=True, encoding='utf-8')
                etree.fromstring(data)
            if info.filename == 'EPUB/toc.ncx':
                txt = data.decode('utf-8')
                txt = re.sub(r'<text>(.*?)</text>', lambda m: '<text>' + html.escape(fold(html.unescape(m.group(1))), quote=False) + '</text>', txt)
                data = txt.encode('utf-8')
            zout.writestr(info.filename, data, compress_type=zipfile.ZIP_DEFLATED)
    z = zipfile.ZipFile(DST)
    assert z.testzip() is None and z.infolist()[0].filename == 'mimetype'
    etree.fromstring(z.read('EPUB/content.opf'))
    print('built', DST, DST.stat().st_size)

def cookies():
    from upload_sea import load_cookies
    return load_cookies()

def session():
    s = requests.Session(); s.headers['User-Agent'] = 'Hermes-Upload/1.0'
    for k, v in cookies().items():
        s.cookies.set(k, v, domain='.taratsa.id'); s.cookies.set(k, v, domain='pustaka.taratsa.id')
    return s

def exact_ids(d, fmt='epub'):
    out = set()
    for x in d.get('results', []):
        fm = [str(f).lower() for f in (x.get('formats') or [])]
        if x.get('exact_match') and (x.get('has_format') or any(fmt in f for f in fm)):
            out.add(int(x['book_id']))
    return sorted(out)

def check(s, t, fmt='epub'):
    r = s.get(BASE + '/api/webhook/check', params={'title': t, 'format': fmt}, timeout=60)
    if r.status_code != 200: raise SystemExit(f'check HTTP {r.status_code}')
    return r.json()

def page(s, bid):
    for _ in range(12):
        r = s.get(f'{BASE}/book/{bid}/', timeout=60, allow_redirects=True)
        if r.status_code == 200:
            r.encoding = 'utf-8'; t = r.text
            h1 = re.search(r'<h1[^>]*>(.*?)</h1>', t, re.S)
            prop = lambda p: (re.findall(rf'property="{re.escape(p)}" content="([^"]*)"', t) or [''])
            return {'url': r.url,
                    'title': html.unescape(re.sub('<[^>]+>', '', h1.group(1))).strip() if h1 else '',
                    'authors': prop('book:author'), 'publisher': prop('book:publisher')[0],
                    'date': prop('book:release_date')[0],
                    'formats': sorted(set(re.findall(rf'/read/{bid}/([a-z0-9]+)', t))),
                    'source_present': ITEM in html.unescape(t)}
        time.sleep(15)
    return {'error': f'page http {r.status_code}', 'url': r.url}

def main():
    s = session()
    pre = check(s, TITLE, 'epub'); pre_ids = exact_ids(pre)
    short = check(s, 'The Malay Archipelago', 'epub')
    print('precheck full-title exact ids:', pre_ids, '| count', pre.get('count'))
    print('precheck short-title exact ids:', exact_ids(short), '| count', short.get('count'))
    if pre_ids:
        print('EXISTS, not uploading'); return 0
    build()
    with DST.open('rb') as fh:
        r = s.post(BASE + '/api/webhook/upload', files={'file': (DST.name, fh, 'application/epub+zip')}, timeout=900)
    body = r.json() if 'json' in r.headers.get('content-type', '') else r.text[:300]
    print('upload', r.status_code, body)
    bid = body.get('book_id') if isinstance(body, dict) else None
    if not bid: raise SystemExit('no book_id')
    bid = int(bid); ids = []
    for _ in range(8):
        time.sleep(10)
        ids = exact_ids(check(s, TITLE, 'epub'))
        if bid in ids: break
    meta = page(s, bid)
    checks = {
        'exact_epub_in_db': bid in ids,
        'title': meta.get('title') == TITLE,
        'author': any('Wallace' in a for a in meta.get('authors', [])),
        'publisher': meta.get('publisher') == PUBLISHER,
        'date': meta.get('date', '').startswith('1869'),
        'epub': 'epub' in meta.get('formats', []),
        'source_present': meta.get('source_present') is True,
    }
    row = {'book_id': bid, 'status': 'uploaded' if all(checks.values()) else 'unverified',
           'http': r.status_code, 'response': body, 'page': meta, 'checks': checks,
           'source': ITEM, 'precheck_full': pre, 'precheck_short': short}
    LOG.open('a').write(json.dumps(row, ensure_ascii=False) + '\n')
    print(json.dumps({'book_id': bid, 'checks': checks, 'page': meta}, ensure_ascii=False, indent=1))
    return 0 if all(checks.values()) else 1

if __name__ == '__main__':
    sys.exit(main())
