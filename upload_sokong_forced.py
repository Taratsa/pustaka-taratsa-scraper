#!/usr/bin/env python3
"""Force-upload the five rebuilt SOKONG files and verify the newest record per title."""
import html
import json
import re
import sys
import time
import unicodedata

import requests

ROOT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
OUT = ROOT + '/output/sokong'
BASE = 'https://pustaka.taratsa.id'
PUNCT = {'\u2018': "'", '\u2019': "'", '\u201c': '"', '\u201d': '"', '\u2013': '-', '\u2014': '-'}


def norm(v):
    v = html.unescape(v or '')
    for a, b in PUNCT.items():
        v = v.replace(a, b)
    v = unicodedata.normalize('NFKD', v)
    v = ''.join(c for c in v if not unicodedata.combining(c))
    v = re.sub(r'[^0-9a-zA-Z]+', ' ', v)
    return re.sub(r'\s+', ' ', v).strip().lower()


sys.path.insert(0, ROOT)
from upload_sea import load_cookies
from upload_ypkp1965 import upload_file

s = requests.Session()
s.headers['User-Agent'] = 'Hermes-Upload/1.0'
for n, v in load_cookies().items():
    s.cookies.set(n, v, domain='.taratsa.id')
    s.cookies.set(n, v, domain='pustaka.taratsa.id')


def ids_for(title):
    for _ in range(3):
        try:
            d = s.get(BASE + '/api/webhook/check', params={'title': title, 'format': 'pdf'}, timeout=60).json()
            return sorted(int(x['book_id']) for x in d.get('results', []) if x.get('exact_match'))
        except Exception:  # noqa: BLE001
            time.sleep(4)
    return []


rows = json.load(open(OUT + '/manifest_fix4.json'))
out = []
for i, row in enumerate(rows, 1):
    title = row['title']
    before = set(ids_for(title))
    res = upload_file(s, row['file'])
    body = res.get('body') or {}
    print(i, 'POST', res.get('http'), '| echo:', str(body.get('title'))[:60], '|', body.get('author'), flush=True)
    new_id = None
    for _ in range(20):
        time.sleep(9)
        now = set(ids_for(title))
        fresh = sorted(now - before)
        # newest record is the largest id that actually serves a page
        for cand in sorted(set(fresh) | now, reverse=True):
            r = s.get(f'{BASE}/book/{cand}/', timeout=60, allow_redirects=True)
            if r.status_code == 200:
                new_id = cand
                break
        if new_id:
            break
    if not new_id:
        print(i, 'NO SERVING RECORD', title, flush=True)
        out.append({'title': title, 'status': 'no_record'})
        continue
    r = s.get(f'{BASE}/book/{new_id}/', timeout=60, allow_redirects=True)
    r.encoding = 'utf-8'
    t = r.text
    probs = []
    tm = re.search(r'<h1[^>]*>(.*?)</h1>', t, re.S)
    live = html.unescape(re.sub(r'<[^>]+>', '', tm.group(1))).strip() if tm else ''
    if norm(live) != norm(title):
        probs.append(f'title {live!r}')
    au = re.findall(r'property="book:author" content="([^"]*)"', t)
    pm = re.search(r'property="book:publisher" content="([^"]*)"', t)
    rd = re.search(r'property="book:release_date" content="([^"]*)"', t)
    if not au:
        probs.append('author empty')
    if not pm or norm(pm.group(1)) != norm(row['publisher']):
        probs.append(f'publisher {pm.group(1) if pm else None!r}')
    if not rd or rd.group(1) != row['date']:
        probs.append(f'date {rd.group(1) if rd else None!r}')
    if 'pdf' not in re.findall(r'/read/\d+/([a-z0-9]+)', t):
        probs.append('pdf missing')
    status = 'ok' if not probs else 'broken'
    print(i, new_id, status, probs, title, flush=True)
    out.append({'slug': row['slug'], 'title': title, 'book_id': new_id, 'status': status,
                'problems': probs, 'url': r.url, 'superseded': sorted(before)})
    time.sleep(4)

json.dump(out, open(OUT + '/verify_forced.json', 'w'), ensure_ascii=False, indent=1)
print('done', [(x.get('book_id'), x['status']) for x in out])
