"""Decide the canonical id per SOKONG title and list every junk id in the range."""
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

s = requests.Session()
s.headers['User-Agent'] = 'Hermes-Upload/1.0'
for n, v in load_cookies().items():
    s.cookies.set(n, v, domain='.taratsa.id')
    s.cookies.set(n, v, domain='pustaka.taratsa.id')

man = json.load(open(OUT + '/manifest.json'))
canonical = {}
for row in man:
    d = s.get(BASE + '/api/webhook/check', params={'title': row['title'], 'format': 'pdf'}, timeout=60).json()
    ex = [x for x in d.get('results', []) if x.get('exact_match') and x.get('has_format')]
    canonical[row['title']] = sorted(int(x['book_id']) for x in ex)
    print(f"{row['title'][:42]:42} -> {canonical[row['title']]}", flush=True)
    time.sleep(0.4)

canon_ids = {i for v in canonical.values() for i in v}
print()
print('titles with no record:', [t for t, v in canonical.items() if not v])
print('titles with >1 record:', {t: v for t, v in canonical.items() if len(v) > 1})

# every id in the touched range
lo, hi = 25700, 25760
junk = []
for bid in range(lo, hi + 1):
    if bid in canon_ids:
        continue
    r = s.get(f'{BASE}/book/{bid}/', timeout=45, allow_redirects=True)
    title = ''
    if r.status_code == 200:
        r.encoding = 'utf-8'
        tm = re.search(r'<h1[^>]*>(.*?)</h1>', r.text, re.S)
        title = html.unescape(re.sub(r'<[^>]+>', '', tm.group(1))).strip() if tm else ''
    else:
        # ask the API by each canonical title, else leave blank
        title = ''
    junk.append({'book_id': bid, 'http': r.status_code, 'title': title})
    print(f"  {bid} {r.status_code} {title[:60]}", flush=True)
    time.sleep(0.3)

json.dump({'canonical': canonical, 'range_scan': junk},
          open(OUT + '/canonical_audit.json', 'w'), ensure_ascii=False, indent=1)
print()
print('canonical ids:', sorted(canon_ids))
