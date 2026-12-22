"""Final table: every SOKONG-related id, its title, and whether it serves."""
import html
import json
import re
import sys
import time

import requests

ROOT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
OUT = ROOT + '/output/sokong'
BASE = 'https://pustaka.taratsa.id'

sys.path.insert(0, ROOT)
from upload_sea import load_cookies
s = requests.Session()
s.headers['User-Agent'] = 'Hermes-Upload/1.0'
for n, v in load_cookies().items():
    s.cookies.set(n, v, domain='.taratsa.id')
    s.cookies.set(n, v, domain='pustaka.taratsa.id')

known_titles = [r['title'] for r in json.load(open(OUT + '/manifest.json'))]
id_title = {}
for t in known_titles:
    d = s.get(BASE + '/api/webhook/check', params={'title': t, 'format': 'pdf'}, timeout=60).json()
    for x in d.get('results', []):
        if x.get('exact_match'):
            id_title[int(x['book_id'])] = x['title']
# legacy-titled leftovers
for t in ('SOKONG! (1080 x 1080 px) - 14', 'PENANDA MENUNJU SENJA', 'Dokumen Pindaian',
          'Microsoft Word - tulisan - Satria Parabawa.docx', '63 km 3088 mdpl'):
    d = s.get(BASE + '/api/webhook/check', params={'title': t, 'format': 'pdf'}, timeout=60).json()
    for x in d.get('results', []):
        if x.get('exact_match'):
            id_title.setdefault(int(x['book_id']), x['title'])

rows = []
for bid in sorted(id_title):
    r = s.get(f'{BASE}/book/{bid}/', timeout=45, allow_redirects=True)
    r.encoding = 'utf-8'
    live = ''
    if r.status_code == 200:
        tm = re.search(r'<h1[^>]*>(.*?)</h1>', r.text, re.S)
        live = html.unescape(re.sub(r'<[^>]+>', '', tm.group(1))).strip() if tm else ''
    rows.append({'book_id': bid, 'db_title': id_title[bid], 'live_title': live,
                 'http': r.status_code, 'serves': r.status_code == 200,
                 'canonical_title': id_title[bid] in known_titles})
    print(f"{bid} {r.status_code} canon={id_title[bid] in known_titles!s:5} {id_title[bid][:55]}", flush=True)
    time.sleep(0.4)

json.dump(rows, open(OUT + '/final_table.json', 'w'), ensure_ascii=False, indent=1)
serving = [r for r in rows if r['serves'] and r['canonical_title']]
print()
print('total records', len(rows))
print('serving canonical', len(serving))
print('non-serving canonical', [r['book_id'] for r in rows if r['canonical_title'] and not r['serves']])
print('junk', [r['book_id'] for r in rows if not r['canonical_title']])
