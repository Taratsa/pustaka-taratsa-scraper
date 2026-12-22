#!/usr/bin/env python3
"""Download Komnas Perempuan Laporan Pemantauan HAM PDFs with embedded catalogue metadata.

Local copies only. No upload. Rights basis is pending (see output notes).
Verifies %PDF- header before writing, embeds title/publisher/date from records.json.
"""
import json, os, sys, time, urllib.request, re
WS = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
sys.path.insert(0, WS)
from pustaka.pdf import embed_pdf_metadata  # noqa: E402

OUT = os.path.join(WS, 'output', 'komnas_perempuan')
FILES = os.path.join(OUT, 'files')
os.makedirs(FILES, exist_ok=True)
UA = 'Mozilla/5.0'
PUBLISHER = 'Komnas Perempuan'
d = json.load(open(os.path.join(OUT, 'records.json')))
items = [r for r in d['records'] if r['has_pdf']]
manifest = []


def slug(s):
    s = re.sub(r'[^A-Za-z0-9]+', '-', s).strip('-').lower()
    return s[:90] or 'item'


for i, r in enumerate(items, 1):
    slug_id = r['url'].rstrip('/').split('/')[-1]
    dest = os.path.join(FILES, f'{slug_id}.pdf')
    status = ''
    try:
        if not (os.path.exists(dest) and os.path.getsize(dest) > 0):
            req = urllib.request.Request(r['pdf_links'][0], headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=300) as resp:
                body = resp.read()
            if not body.startswith(b'%PDF-'):
                raise RuntimeError('response is not a PDF')
            open(dest, 'wb').write(body)
            status = 'downloaded'
        else:
            status = 'exists'
        embed_pdf_metadata(
            dest, title=r['title'], author='unknown', subject='Laporan Pemantauan HAM',
            keywords=f'Komnas Perempuan; Laporan Pemantauan HAM; {r["date_text"]}',
            publisher=PUBLISHER, publication_date=r['date_text'], write_xmp=True, backup=False)
        status += '+embedded'
    except Exception as e:
        status = f'failed: {str(e)[:120]}'
    manifest.append({'id': slug_id, 'title': r['title'], 'date': r['date_text'], 'url': r['url'],
                     'pdf_url': r['pdf_links'][0], 'file': dest if os.path.exists(dest) else None,
                     'status': status})
    print(f'[{i}/{len(items)}] {status[:60]} {r["title"][:60]}', flush=True)
    time.sleep(1.0)

json.dump(manifest, open(os.path.join(OUT, 'manifest.json'), 'w'), ensure_ascii=False, indent=1)
from collections import Counter
print('DONE', Counter(m['status'].split('+')[0].split(':')[0] for m in manifest), flush=True)
