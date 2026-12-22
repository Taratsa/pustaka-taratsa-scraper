#!/usr/bin/env python3
"""Download the 26 Suara Rakyat issue PDFs + build the 32-item PDF plan (no OCR)."""
import json, os, re, time, io
import requests
from urllib.parse import urljoin, unquote
from pypdf import PdfReader

UA = 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
ROOT = 'output/marxists_indones'
OUT = ROOT + '/pdf'
os.makedirs(OUT, exist_ok=True)
S = requests.Session()
S.headers['User-Agent'] = UA

MONTHS = {'januari': 1, 'februari': 2, 'maret': 3, 'april': 4, 'mei': 5, 'juni': 6, 'juli': 7,
          'agustus': 8, 'september': 9, 'oktober': 10, 'november': 11, 'desember': 12}

plan = []

# ---- 1. Suara Rakyat issues -------------------------------------------------
IDX = 'https://www.marxists.org/indonesia/indones/Suara%20Rakyat/index.htm'
raw = S.get(IDX, timeout=60).content
html = raw.decode('cp1252', 'replace')
links = re.findall(r'<a\s+href="([^"]+\.pdf)"[^>]*>(.*?)</a>', html, re.S | re.I)
print('Suara Rakyat issue links:', len(links), flush=True)
for href, label in links:
    label = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', label)).strip()
    url = urljoin(IDX, href)
    stamp = re.match(r'(\d{4})(\d{2})(\d{2})', unquote(href.split('/')[-1]))
    y, m, d = (int(stamp.group(1)), int(stamp.group(2)), int(stamp.group(3))) if stamp else (None, None, None)
    # "1 April (Tahun ke 2, No. 1)" -> "Suara Rakyat, 1 April 1919 (Tahun ke 2, No. 1)"
    m2 = re.match(r'(.*?)\s*\((.*?)\)\s*$', label)
    when, issue = (m2.group(1), m2.group(2)) if m2 else (label, '')
    title = f'Suara Rakyat, {when} {y} ({issue})' if issue else f'Suara Rakyat, {when} {y}'
    fn = f'{OUT}/suara-rakyat-{y}{m:02d}{d:02d}.pdf'
    if not (os.path.exists(fn) and os.path.getsize(fn) > 1000):
        for i in range(3):
            try:
                r = S.get(url, timeout=180)
                if r.status_code == 200 and r.content[:4] == b'%PDF':
                    open(fn, 'wb').write(r.content)
                    break
                print('  bad', r.status_code, url, flush=True)
            except Exception as e:
                print('  retry', i, type(e).__name__, flush=True)
            time.sleep(4 + 4 * i)
        time.sleep(1.2)
    ok = os.path.exists(fn) and open(fn, 'rb').read(4) == b'%PDF'
    pages = None
    if ok:
        try:
            pages = len(PdfReader(fn).pages)
        except Exception:
            ok = False
    plan.append({'group': 'suara-rakyat', 'title': title, 'author': 'PKI',
                 'date': f'{y}-{m:02d}-{d:02d}', 'publisher': '[s.n.]',
                 'source': url, 'file': fn, 'valid': ok, 'pages': pages,
                 'bytes': os.path.getsize(fn) if os.path.exists(fn) else 0})
    print(('ok ' if ok else 'BAD'), title[:60], pages, flush=True)

# ---- 2. the six PDF-only works ---------------------------------------------
E = json.load(open(ROOT + '/entries.json'))
for e in E:
    if e.get('kind') != 'pdf':
        continue
    src = ROOT + '/' + e['url'].split('/')[-1]
    from urllib.parse import unquote as uq
    src = ROOT + '/' + uq(e['url'].split('/')[-1])
    ok = os.path.exists(src) and open(src, 'rb').read(4) == b'%PDF'
    pages = len(PdfReader(src).pages) if ok else None
    mo = None
    for w in re.findall(r'[A-Za-z]+', e.get('month') or ''):
        if w.lower() in MONTHS:
            mo = MONTHS[w.lower()]
            break
    yr = re.search(r'(1[89]\d\d|20\d\d)', e.get('year') or '')
    date = f'{yr.group(1)}-{(mo or 1):02d}-01' if yr else None
    author = re.split(r'\s*\(', e.get('author') or '')[0].strip() or None
    plan.append({'group': 'pdf-only', 'title': re.sub(r'\s+', ' ', e['title']).strip(),
                 'author': author, 'date': date, 'publisher': '[s.n.]', 'source': e['url'],
                 'file': src, 'valid': ok, 'pages': pages, 'bytes': os.path.getsize(src) if ok else 0})
    print(('ok ' if ok else 'BAD'), e['title'][:60], pages, flush=True)

json.dump(plan, open(ROOT + '/pdf_plan.json', 'w'), ensure_ascii=False, indent=1)
print('PLAN', len(plan), 'valid', sum(p['valid'] for p in plan), 'MB', round(sum(p['bytes'] for p in plan) / 1e6, 1))
