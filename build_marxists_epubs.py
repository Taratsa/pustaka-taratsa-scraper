#!/usr/bin/env python3
"""Build EPUBs from marxists.org/indonesia/indones/ HTML pages.

One EPUB per index entry. Collection index pages (DAFTAR ISI with >=4 chapter
links) become multi-chapter EPUBs; single pages become one-chapter EPUBs.
Metadata: title/author/year from the catalogue table, publisher from the page's
own "Sumber:" credit, dc:source = the page URL.
"""
import json, os, re, time, hashlib, sys, html as htmlmod
import requests
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from bs4.element import Comment
from ebooklib import epub

BASE = 'https://www.marxists.org/indonesia/indones/'
UA = 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
ROOT = 'output/marxists_indones'
CACHE = ROOT + '/cache'
OUT = ROOT + '/epub'
os.makedirs(CACHE, exist_ok=True)
os.makedirs(OUT, exist_ok=True)

S = requests.Session()
S.headers['User-Agent'] = UA

FILES_SEEN = {}

MONTHS = {'januari': 1, 'jan': 1, 'februari': 2, 'pebruari': 2, 'feb': 2, 'maret': 3,
          'april': 4, 'apr': 4, 'mei': 5, 'juni': 6, 'juni': 6, 'juli': 7, 'agustus': 8,
          'agu': 8, 'agt': 8, 'september': 9, 'sept': 9, 'sep': 9, 'oktober': 10,
          'okt': 10, 'november': 11, 'nopember': 11, 'nov': 11, 'desember': 12, 'des': 12}


def cache_path(url):
    return os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest() + '.html')


def fetch(url, tries=3):
    p = cache_path(url)
    if os.path.exists(p):
        return open(p, 'rb').read()
    for i in range(tries):
        try:
            r = S.get(url, timeout=90)
            if r.status_code == 200 and r.content:
                open(p, 'wb').write(r.content)
                time.sleep(1.2)  # robots.txt Crawl-delay: 1
                return r.content
            print('  HTTP', r.status_code, url, flush=True)
        except Exception as e:
            print('  retry', i, type(e).__name__, url, flush=True)
        time.sleep(3 + 3 * i)
    return None


def decode(raw):
    head = raw[:2000].decode('ascii', 'replace').lower()
    if 'utf-8' in head:
        try:
            return raw.decode('utf-8')
        except UnicodeDecodeError:
            pass
    return raw.decode('cp1252', 'replace')


def txt(el):
    s = el.get_text(' ') if el else ''
    s = s.replace('\xa0', ' ').replace('\u00ad', '')
    return re.sub(r'\s+', ' ', s).strip()


# ---------------------------------------------------------------- metadata
PUB_MARK = re.compile(r'(penerbit|terbitan|cetakan[^,;]*penerbit|toko buku|yayasan|balai pustaka|'
                      r'institut|lembaga|pustaka|badan penerbit)', re.I)


def parse_sumber(sumber):
    """Return (publisher, year) from a 'Sumber:' credit, or (None, None)."""
    if not sumber:
        return None, None
    s = sumber.strip().rstrip('.')
    year = None
    m = re.search(r'\b(1[89]\d\d|20\d\d)\b', s)
    if m:
        year = m.group(1)
    # candidate chunks: split on , ; . but keep internal quotes
    chunks = [c.strip() for c in re.split(r'[,;.]', s) if c.strip()]
    pub = None
    for c in chunks:
        c2 = re.sub(r'^(terbitan|cetakan[^:]*:|dicetak oleh)\s+', '', c, flags=re.I).strip()
        c2 = re.sub(r'^(oleh|dari)\s+', '', c2, flags=re.I).strip(' :"“”')
        if not c2 or re.fullmatch(r'(1[89]\d\d|20\d\d)', c2):
            continue
        if PUB_MARK.search(c2) or re.match(r'^(yayasan|penerbit|terbitan)\b', c, re.I):
            c2 = re.sub(r'\s+(jakarta|jogja|yogyakarta|bandung|surabaya|medan|bukittinggi)\b.*$', '', c2, flags=re.I)
            c2 = re.sub(r'\b(1[89]\d\d|20\d\d)\b.*$', '', c2).strip(' ,')
            if c2 and not re.fullmatch(r'(1[89]\d\d|20\d\d)', c2):
                pub = c2
                break
    if pub:
        # keep the printed imprint ("Penerbit Jendela" is the name, not "Jendela")
        pub = re.sub(r'^terbitan\s+', '', pub, flags=re.I).strip()
        pub = re.sub(r'\s+(jakarta|jogja|yogyakarta)\b.*$', '', pub, flags=re.I).strip(' ,')
    return pub, year



PUB_OVERRIDE = {
    'Aksi Massa': 'Teplok Press',
    'Politik': 'Marjin Kiri',
    'Rencana Ekonomi Berjuang': 'Marjin Kiri',
    'Muslihat': 'Marjin Kiri',
    'Nasrani-Yahudi dalam Tinjauan Madilog': 'Toko Buku dan Percetakan Nusantara',
    'Menempuh Jalan Rakyat': 'Yayasan Pembaruan',
    'Dokumen-Dokumen Kongres Nasional ke-VI Partai Komunis Indonesia': None,
}


def normalise_publisher(title, pub, sumber):
    if title in PUB_OVERRIDE:
        return PUB_OVERRIDE[title]
    if not pub:
        return pub
    p = pub.replace('\u201c', '"').replace('\u201d', '"')
    p = re.sub(r'\s+', ' ', p).strip(' ,;:')
    p = re.sub(r'^jakarta\s*:\s*', '', p, flags=re.I)
    if p.lower().startswith('yayasan'):
        p = 'Yayasan Pembaruan'
    p = p.strip('"').strip()
    if len(p) > 60 or p.lower().startswith(('diambil dari', 'dengan ijin', 'cetakan')):
        return None
    return p


def author_from_title(title):
    t = title.lower()
    if 'politbiro cc pki' in t or 'politbiro cc-pki' in t:
        return 'Politbiro CC PKI'
    if 'kongres nasional' in t and 'partai komunis indonesia' in t:
        return 'Partai Komunis Indonesia'
    if 'partai komunis indonesia' in t:
        return 'Partai Komunis Indonesia'
    if 'cc pki' in t:
        return 'CC PKI'
    if re.search(r'\bpki\b', t):
        return 'PKI'
    return None


AUTHOR_OK = re.compile(r'^[A-Z]')
AUTHOR_BAD = re.compile(r'^(statemen|pesan|dokumen|lihat|pada|dikeluarkan|catatan|sumber|\(\s*sidang)', re.I)


def clean_author(raw, title):
    a = (raw or '').strip().strip('.').strip()
    a = re.sub(r'\s+', ' ', a)
    if not a:
        return None, 'none'
    if AUTHOR_BAD.match(a):
        m = re.search(r'(politbiro\s+cc[\s-]*pki|cc\s*pki|pki)', a, re.I)
        if m:
            return m.group(1).upper().replace('  ', ' ').title().replace('Pki', 'PKI'), 'from statement line'
        return None, 'descriptive text only'
    if a.startswith('('):
        return None, 'parenthetical'
    a = re.split(r'\s*\(', a)[0]
    a = re.split(r',', a)[0].strip()
    if not a or not AUTHOR_OK.match(a):
        return None, 'unparsed'
    if a.lower() in ('tanpa penulis', 'anonim'):
        return a.title(), 'stated'
    return a, 'index'


def pick_date(year, month):
    y = None
    m = re.search(r'(1[89]\d\d|20\d\d)', year or '')
    if m:
        y = m.group(1)
    mo = None
    for word in re.findall(r'[A-Za-z]+', month or ''):
        if word.lower() in MONTHS:
            mo = MONTHS[word.lower()]
            break
    if not y:
        return None
    if mo:
        return f'{y}-{mo:02d}-01'
    return f'{y}-01-01'


# ---------------------------------------------------------------- html
DROP_SELECTORS = ['script', 'style', 'link', 'meta', 'title']


def chapter_links(soup, page_url):
    """Same-directory .htm/.html links in document order (the DAFTAR ISI)."""
    base_dir = page_url.rsplit('/', 1)[0] + '/'
    out = []
    for a in soup.find_all('a', href=True):
        h = a['href'].strip()
        if h.startswith(('http:', 'https:', 'mailto:', '#', 'javascript:')):
            continue
        if not re.search(r'\.html?$', h, re.I):
            continue
        if re.search(r'(^|/)(index|default)\.html?$', h, re.I):
            continue
        if '/' in h:
            continue
        u = urljoin(base_dir, h)
        if u not in out:
            out.append(u)
    return out


def clean_body(soup, page_url, drop_headings=False, internal_map=None):
    # many MIA pages are bare fragments with no <html>/<body> wrapper
    body = soup.find('body') or soup
    if body is None:
        return None
    base_dir = page_url.rsplit('/', 1)[0] + '/'
    for sel in DROP_SELECTORS:
        for el in body.find_all(sel):
            el.decompose()
    # comment nodes crash ebooklib's nav writer (elem.get returns None on Comment)
    for c in body.find_all(string=lambda t: isinstance(t, Comment)):
        c.extract()
    # banner link wrapping the archive logo
    for a in body.find_all('a'):
        img = a.find('img')
        if img and 'banner' in (img.get('src') or ''):
            a.decompose()
    # footer nav
    for p in body.find_all('p', class_='footer'):
        prev = p.find_previous_sibling('hr')
        if prev is not None:
            prev.decompose()
        p.decompose()
    # in-text nav lines ("DAFTAR ISI" + next-chapter links) belong to site chrome
    chapter_urls = set(internal_map or ())
    for p in body.find_all(['p', 'table']):
        links = p.find_all('a', href=True)
        if not links:
            continue
        hrefs = [urljoin(base_dir, a['href']) for a in links]
        if all(h in chapter_urls or re.search(r'(^|/)(index|default)\.html?$', h, re.I) for h in hrefs) \
                and len(p.get_text(strip=True)) < 60:
            p.decompose()
    # bare <hr class="end"> separators carry no meaning inside an epub
    for hr in body.find_all('hr'):
        hr.decompose()
    # empty paragraphs
    for p in body.find_all('p'):
        if not p.get_text(strip=True) and not p.find('img'):
            p.decompose()
    if drop_headings:
        for tag in ('h1', 'h2'):
            for h in body.find_all(tag):
                h.decompose()
    # links
    base_dir = page_url.rsplit('/', 1)[0] + '/'
    for a in body.find_all('a', href=True):
        h = a['href'].strip()
        if h.startswith(('mailto:', '#', 'javascript:')):
            continue
        target = urljoin(base_dir, h)
        if internal_map and target in internal_map:
            a['href'] = internal_map[target]
        elif not h.startswith(('http://', 'https://')):
            a['href'] = target
    for img in body.find_all('img'):
        src = img.get('src') or ''
        if src and not src.startswith(('http://', 'https://', 'data:')):
            img['src'] = urljoin(base_dir, src)
    return body


def slugify(s):
    s = s.replace('&', ' dan ')
    s = re.sub(r'[^\w\s-]', '', s, flags=re.UNICODE)
    s = re.sub(r'\s+', '-', s.strip()).lower()
    s = re.sub(r'-+', '-', s)
    return s[:80].strip('-')


def body_html(body):
    parts = []
    for child in body.children:
        s = str(child).strip()
        if not s:
            continue
        if s in ('<br/>', '<br>'):
            continue
        parts.append(s)
    h = '\n'.join(parts)
    h = h.replace('&shy;', '').replace('\u00ad', '')
    return h


def build_one(entry, idx):
    url = entry['url']
    raw = fetch(url)
    if raw is None:
        return {'status': 'fetch-failed', 'title': entry['title']}
    html = decode(raw)
    soup = BeautifulSoup(html, 'html.parser')

    # title / author page-side
    h1 = soup.find('h1')
    h2 = soup.find('h2')
    page_title = txt(h1) or txt(soup.find('title'))
    # Sumber credit
    sumber = ''
    for p in soup.find_all('p'):
        t = p.get_text(' ', strip=True)
        if re.match(r'^\s*Sumber\b', t, re.I):
            sumber = re.sub(r'^\s*Sumber\s*:?\s*', '', t, flags=re.I)
            break
    pub, pub_year = parse_sumber(sumber)

    title = htmlmod.unescape(re.sub(r'\s+', ' ', entry['title'])).strip()
    pub = normalise_publisher(title, pub, sumber)
    author, author_basis = clean_author(entry.get('author'), title)
    if not author:
        author, author_basis = author_from_title(title), 'derived-from-title'
        if not author:
            author_basis = 'none'
    date = pick_date(entry.get('year'), entry.get('month'))

    chapters = chapter_links(soup, url)
    is_collection = len(chapters) >= 4

    book = epub.EpubBook()
    book.set_identifier('mia-' + hashlib.sha1(url.encode()).hexdigest()[:16])
    book.set_title(title)
    book.set_language('id')
    if author:
        book.add_author(author)
    if date:
        book.add_metadata('DC', 'date', date)
    book.add_metadata('DC', 'publisher', pub or '[s.n.]')
    book.add_metadata('DC', 'source', url)
    book.add_metadata('DC', 'subject', 'Sejarah Marxisme Indonesia')
    if entry.get('month'):
        book.add_metadata('DC', 'description', f"Judul asli: {page_title}. Bulan: {entry['month']}.")

    items = []
    internal_map = {}
    if is_collection:
        for i, cu in enumerate(chapters, start=1):
            internal_map[cu] = f'ch{i:03d}.xhtml'

    # front matter = the index page itself
    body = clean_body(soup, url, drop_headings=False, internal_map=internal_map)
    if body is None:
        return {'status': 'no-body', 'title': title}
    c0 = epub.EpubHtml(title=title, file_name='ch000.xhtml', lang='id')
    has_h1 = bool(body.find('h1'))
    head = '' if has_h1 else f'<h1>{title}</h1>'
    c0.content = head + body_html(body)
    items.append(c0)

    failed = []
    if is_collection:
        for i, cu in enumerate(chapters, start=1):
            craw = fetch(cu)
            if craw is None:
                failed.append(cu)
                continue
            csoup = BeautifulSoup(decode(craw), 'html.parser')
            ch1 = txt(csoup.find('h1'))
            ch2 = txt(csoup.find('h2'))
            cbody = clean_body(csoup, cu, drop_headings=True, internal_map=internal_map)
            if cbody is None:
                failed.append(cu)
                continue
            h = body_html(cbody)
            heading = ''
            first_h = cbody.find(['h3', 'h4'])
            if first_h:
                heading = txt(first_h)
            label = heading or ch1 or f'Bagian {i}'
            ci = epub.EpubHtml(title=label[:120], file_name=f'ch{i:03d}.xhtml', lang='id')
            ci.content = h
            items.append(ci)

    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    style = epub.EpubItem(uid='style', file_name='style/main.css', media_type='text/css',
                          content='body{font-family:serif;line-height:1.5;margin:1em}'
                                  'h1,h2,h3{line-height:1.25}p{margin:0 0 .7em;text-align:justify}'
                                  'blockquote{margin:1em 2em;font-style:italic}')
    book.add_item(style)
    for it in items:
        it.add_item(style)
        book.add_item(it)
    book.toc = tuple(items[1:] if len(items) > 1 else items)
    book.spine = ['nav'] + items

    slug = slugify(title)
    fname = os.path.join(OUT, f'{slug}.epub')
    if fname in FILES_SEEN and FILES_SEEN[fname] != url:
        slug = f'{slug[:70]}-{entry.get("year") or "x"}'
        fname = os.path.join(OUT, f'{slug}.epub')
    FILES_SEEN[fname] = url
    epub.write_epub(fname, book, {})
    return {'status': 'ok', 'title': title, 'author': author, 'author_basis': author_basis,
            'date': date, 'publisher': pub or '[s.n.]', 'publisher_basis': 'sumber' if pub else 's.n.',
            'sumber': sumber[:120], 'source': url, 'chapters': len(items),
            'is_collection': is_collection, 'failed_chapters': failed, 'file': fname,
            'bytes': os.path.getsize(fname)}


def main():
    entries = json.load(open(ROOT + '/entries.json'))
    entries = [e for e in entries if e.get('kind') == 'html']
    results = []
    for i, e in enumerate(entries):
        try:
            r = build_one(e, i)
        except Exception as ex:
            r = {'status': 'error', 'title': e['title'], 'error': f'{type(ex).__name__}: {ex}'}
        results.append(r)
        print(f"[{i+1}/{len(entries)}] {r['status']:12s} {r.get('chapters','')!s:>3s}ch "
              f"{r['title'][:52]} | {r.get('author') or '-'}", flush=True)
        json.dump(results, open(ROOT + '/build_result.json', 'w'), ensure_ascii=False, indent=1)
    from collections import Counter
    print('\nSTATUS', dict(Counter(r['status'] for r in results)))
    print('epubs on disk:', len([f for f in os.listdir(OUT) if f.endswith('.epub')]))


if __name__ == '__main__':
    main()
