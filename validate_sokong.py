import collections
import hashlib
import json
import os

import pypdf

ROOT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
prog = json.load(open(ROOT + '/output/sokong/drive_progress.json'))

rows = []
for slug, v in sorted(prog.items()):
    path = v['file']
    data = open(path, 'rb').read()
    digest = hashlib.sha256(data).hexdigest()[:16]
    magic = data[:5]
    try:
        reader = pypdf.PdfReader(path, strict=False)
        pages = len(reader.pages)
        first = (reader.pages[0].extract_text() or '').strip() if pages else ''
        chars = len(first)
        meta = {k: str(x)[:40] for k, x in (reader.metadata or {}).items()}
    except Exception as exc:  # noqa: BLE001
        pages, chars, meta = -1, 0, {'error': str(exc)[:60]}
    rows.append({
        'slug': slug, 'kb': len(data) // 1024, 'pages': pages,
        'p1chars': chars, 'sha': digest, 'magic': magic.decode('latin-1'), 'meta': meta,
    })

for r in sorted(rows, key=lambda x: x['pages'], reverse=True):
    print(f"{r['slug'][:40]:40} {r['kb']:7}KB pages={r['pages']:4} p1chars={r['p1chars']:5} sha={r['sha']} {r['magic']!r}")

print('total MB', sum(r['kb'] for r in rows) // 1024)
dupes = [k for k, c in collections.Counter(r['sha'] for r in rows).items() if c > 1]
print('duplicate content hashes:', dupes)
bad = [r['slug'] for r in rows if r['magic'] != b'%PDF-' or r['pages'] <= 0]
print('bad or pdf-less:', bad)
print('no text layer:', [r['slug'] for r in rows if r['p1chars'] == 0])
json.dump(rows, open(ROOT + '/output/sokong/validation.json', 'w'), indent=1, ensure_ascii=False)
