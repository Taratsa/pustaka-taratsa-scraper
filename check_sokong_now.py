import json
import sys
import requests

sys.path.insert(0, '/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
from upload_sea import load_cookies

BASE = 'https://pustaka.taratsa.id'
s = requests.Session()
s.headers['User-Agent'] = 'Hermes-Upload/1.0'
for n, v in load_cookies().items():
    s.cookies.set(n, v, domain='.taratsa.id')
    s.cookies.set(n, v, domain='pustaka.taratsa.id')

items = json.load(open('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/sokong/items.json'))
queries = ['SOKONG', 'Sokong Publish', 'Tanda Mata Pertemanan', 'Studi Studio', 'Babak Akhir Cinta',
           'Sedekat Dua Ruas Jari', 'Hikayat Benda', 'Seleksi Koleksi']
queries += [i['title'] for i in items]
seen = {}
for q in queries:
    for fmt in ('pdf', 'epub'):
        r = s.get(BASE + '/api/webhook/check', params={'title': q, 'format': fmt}, timeout=60)
        if r.status_code != 200:
            print('HTTP', r.status_code, q, fmt)
            continue
        for x in r.json().get('results', []):
            seen[x['book_id']] = (x.get('title'), x.get('exact_match'), x.get('formats'), x.get('authors'), x.get('publishers'))
hits = {k: v for k, v in seen.items() if any(w in (v[0] or '').lower() for w in ('sokong', 'tanda mata', 'studi studio', 'babak akhir', 'dua ruas', 'hikayat benda', 'seleksi koleksi'))
        or any('sokong' in (a or '').lower() for a in (v[3] or []) + (v[4] or []))}
print('distinct records seen', len(seen), '| SOKONG-looking', len(hits))
for k, v in sorted(hits.items()):
    print(k, v)
