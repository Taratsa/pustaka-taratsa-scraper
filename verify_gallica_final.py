#!/usr/bin/env python3
"""Final verification sweep for the Gallica batch.

Per uploaded book: check API (exact_match + has_format + book_id), /read/<id>/pdf
reachable, and the *server-stored* metadata read back from the check API
(author, publisher). Pages for new books 404 for a while, so /book/<id>/ is
reported but not treated as failure.
"""
import json, sys, time, importlib.util, requests
from collections import Counter
from pathlib import Path

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/logosid_1998/gallica')
spec = importlib.util.spec_from_file_location('u', '/home/xx/data/apps/marxists-upload/upload_marxists.py')
u = importlib.util.module_from_spec(spec); spec.loader.exec_module(u)
B = 'https://pustaka.taratsa.id'
s = requests.Session(); s.headers['User-Agent'] = 'Hermes-Upload/1.0'
for k in ('cf_clearance', 'session', 'remember_token'):
    s.cookies.set(k, u.ENV[k], domain='.taratsa.id')
    if k != 'cf_clearance':
        s.cookies.set(k, u.ENV[k], domain='pustaka.taratsa.id')

res = json.load(open(ROOT / 'upload_result.json'))
out, bad = [], []
for x in sorted(res, key=lambda r: r.get('book') or 0):
    if x.get('status') not in ('ok', 'SKIP-exists') or not x.get('book'):
        bad.append((x['ark'], x.get('status')))
        continue
    bid = x['book']
    row = {'ark': x['ark'], 'book': bid, 'title': x.get('bnf_title')}
    try:
        d = None
        for a in range(3):
            r = s.get(B + '/api/webhook/check', params={'title': x['bnf_title'], 'format': 'pdf'}, timeout=90)
            if r.status_code == 200:
                d = r.json(); break
            time.sleep(5)
        hit = next((h for h in (d or {}).get('results', []) if h['book_id'] == bid), None)
        row['api_ok'] = bool(hit and hit['exact_match'] and hit['has_format'])
        row['server_author'] = (hit or {}).get('authors')
        row['server_publisher'] = (hit or {}).get('publishers')
        rd = s.get(f'{B}/read/{bid}/pdf', timeout=90, stream=True)
        row['read_status'] = rd.status_code
        row['read_bytes_hdr'] = rd.headers.get('content-length')
        rd.close()
        row['page_status'] = s.get(f'{B}/book/{bid}/', timeout=60, allow_redirects=False).status_code
    except Exception as e:
        row['error'] = f'{type(e).__name__}: {e}'
    out.append(row)
    time.sleep(0.6)

(ROOT / 'verify_final.json').write_text(json.dumps(out, ensure_ascii=False, indent=1))
ok = [r for r in out if r.get('api_ok') and r.get('read_status') == 200]
print('checked', len(out), '| api+read OK', len(ok))
print('page status', dict(Counter(r.get('page_status') for r in out)))
print('FAIL:', [(r['ark'], r['book'], r.get('api_ok'), r.get('read_status'), r.get('error')) for r in out if r not in ok])
print('not verifiable (never uploaded):', bad)
noauth = [r['ark'] for r in out if not r.get('server_author')]
nopub = [r['ark'] for r in out if not r.get('server_publisher')]
print('no author on server:', len(noauth), '| no publisher on server:', len(nopub))
ids = Counter(r['book'] for r in out)
print('duplicate book ids:', [k for k, v in ids.items() if v > 1])
