#!/usr/bin/env python3
"""Download every PDF listed in 1998.logosid.app/data/items.json (field `f`). Resumable, polite, verified."""
import json, os, re, time, hashlib, io
import requests
from pypdf import PdfReader

UA = 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
HOME = 'https://1998.logosid.app'
OUT = 'output/logosid_1998'
os.makedirs(OUT + '/files', exist_ok=True)
S = requests.Session()
S.headers['User-Agent'] = UA

items = json.loads(S.get(HOME + '/data/items.json', timeout=90).content)
json.dump(items, open(OUT + '/items.json', 'w'), ensure_ascii=False, indent=1)
print('catalogue items:', len(items), flush=True)

man_path = OUT + '/manifest.json'
man = json.load(open(man_path)) if os.path.exists(man_path) else {}
n_new = 0
for it in items:
    for k, u in enumerate(it.get('f') or []):
        url = u if u.startswith('http') else HOME + u
        key = url
        if key in man and man[key].get('valid'):
            continue
        fn = f"{OUT}/files/{it['id']}{'' if k == 0 else '-' + str(k + 1)}.pdf"
        rec = {'id': it['id'], 'idx': k, 'url': url, 'file': fn, 'valid': False}
        for a in range(3):
            try:
                r = S.get(url, timeout=180)
                if r.status_code == 200 and r.content[:5] == b'%PDF-':
                    open(fn, 'wb').write(r.content)
                    rec.update(bytes=len(r.content), sha256=hashlib.sha256(r.content).hexdigest())
                    try:
                        rec['pages'] = len(PdfReader(io.BytesIO(r.content)).pages)
                        rec['valid'] = True
                    except Exception as e:
                        rec['error'] = 'pdf-parse: ' + str(e)[:60]
                    break
                rec['error'] = f'HTTP {r.status_code} {r.headers.get("content-type", "")}'
            except Exception as e:
                rec['error'] = type(e).__name__
            time.sleep(4 + 4 * a)
        man[key] = rec
        n_new += 1
        print(('ok  ' if rec['valid'] else 'FAIL'), it['id'], rec.get('pages', ''), rec.get('bytes', ''), rec.get('error', ''), flush=True)
        json.dump(man, open(man_path, 'w'), ensure_ascii=False, indent=1)
        time.sleep(1.0)

vals = list(man.values())
print('DONE manifest', len(vals), 'valid', sum(v['valid'] for v in vals),
      'MB', round(sum(v.get('bytes', 0) for v in vals if v['valid']) / 1e6, 1))
