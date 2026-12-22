"""Final verification of the 20 canonical SOKONG records."""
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


audit = json.load(open(OUT + '/canonical_audit.json'))
man = {r['title']: r for r in json.load(open(OUT + '/manifest.json'))}

sys.path.insert(0, ROOT)
from upload_sea import load_cookies
s = requests.Session()
s.headers['User-Agent'] = 'Hermes-Upload/1.0'
for n, v in load_cookies().items():
    s.cookies.set(n, v, domain='.taratsa.id')
    s.cookies.set(n, v, domain='pustaka.taratsa.id')

out = []
for title, ids in audit['canonical'].items():
    row = man[title]
    bid = ids[0]
    r = None
    for _ in range(6):
        r = s.get(f'{BASE}/book/{bid}/', timeout=60, allow_redirects=True)
        if r.status_code == 200:
            break
        time.sleep(15)
    probs = []
    if r is None or r.status_code != 200:
        probs.append(f'http {r.status_code if r is not None else "none"}')
        url = ''
    else:
        r.encoding = 'utf-8'
        t = r.text
        url = r.url
        tm = re.search(r'<h1[^>]*>(.*?)</h1>', t, re.S)
        live = html.unescape(re.sub(r'<[^>]+>', '', tm.group(1))).strip() if tm else ''
        if norm(live) != norm(title):
            probs.append(f'title {live!r}')
        au = re.findall(r'property="book:author" content="([^"]*)"', t)
        if not au or norm(row['author']) not in norm(' '.join(au)):
            probs.append(f'author {au!r}')
        pm = re.search(r'property="book:publisher" content="([^"]*)"', t)
        if not pm or norm(pm.group(1)) != norm(row['publisher']):
            probs.append(f'publisher {pm.group(1) if pm else None!r}')
        rd = re.search(r'property="book:release_date" content="([^"]*)"', t)
        if not rd or rd.group(1) != row['date']:
            probs.append(f'date {rd.group(1) if rd else None!r}')
        if 'pdf' not in re.findall(r'/read/\d+/([a-z0-9]+)', t):
            probs.append('pdf missing')
        if row['source_url'] not in html.unescape(t):
            probs.append('source missing')
    status = 'ok' if not probs else 'broken'
    out.append({'title': title, 'book_id': bid, 'status': status, 'problems': probs, 'url': url})
    print(f"{bid} {status:6} {title[:44]:44} {probs}", flush=True)
    time.sleep(1)

json.dump(out, open(OUT + '/verify_final.json', 'w'), ensure_ascii=False, indent=1)
ok = sum(1 for x in out if x['status'] == 'ok')
print(f'\nchecked {len(out)}: {ok} ok, {len(out) - ok} broken')
