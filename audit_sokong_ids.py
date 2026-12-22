"""Audit every book id this SOKONG batch touched: canonical vs junk."""
import glob
import html
import json
import re
import sys
import time

import requests

ROOT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
OUT = ROOT + '/output/sokong'
BASE = 'https://pustaka.taratsa.id'

ids = set()
for path in glob.glob(OUT + '/upload*.jsonl') + glob.glob(OUT + '/upload*.log'):
    for line in open(path, encoding='utf-8', errors='replace'):
        for m in re.finditer(r"(?:'book_id': |\"book_id\": |\b)(25[6-7]\d{2})", line):
            ids.add(int(m.group(1)))
ids |= {25749, 25750, 25738, 25741, 25743}

sys.path.insert(0, ROOT)
from upload_sea import load_cookies
s = requests.Session()
s.headers['User-Agent'] = 'Hermes-Upload/1.0'
for n, v in load_cookies().items():
    s.cookies.set(n, v, domain='.taratsa.id')
    s.cookies.set(n, v, domain='pustaka.taratsa.id')

man = json.load(open(OUT + '/manifest.json'))
titles = {r['title'] for r in man}
rows = []
for bid in sorted(ids):
    r = s.get(f'{BASE}/book/{bid}/', timeout=60, allow_redirects=True)
    title = ''
    if r.status_code == 200:
        tm = re.search(r'<h1[^>]*>(.*?)</h1>', r.text, re.S)
        title = html.unescape(re.sub(r'<[^>]+>', '', tm.group(1))).strip() if tm else ''
    else:
        # fall back to the check API for the id
        for t in titles:
            d = s.get(BASE + '/api/webhook/check', params={'title': t, 'format': 'pdf'}, timeout=60).json()
            hit = [x for x in d.get('results', []) if x.get('book_id') == bid]
            if hit:
                title = hit[0].get('title', '')
                break
        time.sleep(0.3)
    canonical = title in titles
    rows.append({'book_id': bid, 'http': r.status_code, 'title': title,
                 'canonical': canonical, 'url': r.url})
    print(f"{bid} {r.status_code} {'OK ' if canonical else 'JUNK'} {title[:60]}", flush=True)
    time.sleep(0.5)

json.dump(rows, open(OUT + '/id_audit.json', 'w'), ensure_ascii=False, indent=1)
junk = [r for r in rows if not r['canonical']]
print()
print('ids seen', len(rows), '| canonical', len(rows) - len(junk), '| junk', len(junk))
print('junk ids:', [(r['book_id'], r['title'][:40]) for r in junk])
