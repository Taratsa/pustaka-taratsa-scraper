#!/usr/bin/env python3
"""Resume the one failed Internet Archive download using HTTP range requests."""
from __future__ import annotations
import hashlib, json, time
from pathlib import Path
import requests

OUT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/langka_gerwani')
FILES = OUT / 'files'
UA = 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
URL = 'https://archive.org/download/eki-dio-1-00000/EKI_DIO_1_00000.pdf'
PATH = FILES / 'aadb22e3f5_EKI_DIO_1_00000.pdf'
PART = PATH.with_suffix('.pdf.part')
# Prior failure: 11,271,945 bytes read of ~110 MB expected.
download_url = URL

def total():
    r = requests.get(download_url, headers={'User-Agent': UA, 'Range': 'bytes=0-0'}, stream=True, timeout=(30, 60))
    cr = r.headers.get('content-range') or ''
    r.close()
    if '/' in cr:
        return int(cr.rsplit('/', 1)[1])
    raise RuntimeError(f'no content-range: {r.status_code} {cr!r}')


TOTAL = total()
print('total bytes', TOTAL, flush=True)
have = PART.stat().st_size if PART.exists() else (PATH.stat().st_size if PATH.exists() else 0)
if PATH.exists() and not PART.exists():
    PATH.rename(PART)
    have = PART.stat().st_size
print('resuming at', have, flush=True)
for attempt in range(6):
    if have >= TOTAL:
        break
    h = {'User-Agent': UA, 'Range': f'bytes={have}-'}
    try:
        with requests.get(download_url, headers=h, stream=True, timeout=(30, 120)) as r:
            if r.status_code not in (200, 206):
                raise RuntimeError(f'HTTP {r.status_code}')
            mode = 'ab' if r.status_code == 206 else 'wb'
            if mode == 'wb':
                have = 0
            with open(PART, mode) as f:
                for chunk in r.iter_content(1024 * 512):
                    if chunk:
                        f.write(chunk)
                        have += len(chunk)
            print('attempt', attempt + 1, 'now', have, '/', TOTAL, flush=True)
    except Exception as e:
        print('retry after', type(e).__name__, e, 'have', have, flush=True)
        time.sleep(5 * (attempt + 1))
        have = PART.stat().st_size if PART.exists() else 0

ok = PART.exists() and PART.stat().st_size == TOTAL and PART.read_bytes()[:5] == b'%PDF-'
if ok:
    PART.replace(PATH)
print('done ok=', ok, 'bytes', PATH.stat().st_size if PATH.exists() else 0, flush=True)

rows = [json.loads(l) for l in open(OUT / 'direct_pdf_downloads.jsonl', encoding='utf8')]
for r in rows:
    if r['source_url'] == URL:
        if ok:
            import pypdf
            r.update(status='downloaded', file=str(PATH), bytes=PATH.stat().st_size,
                     pages=len(pypdf.PdfReader(str(PATH), strict=False).pages),
                     sha256=hashlib.sha256(PATH.read_bytes()).hexdigest())
        else:
            r['status'] = 'failed'
        print(json.dumps({k: r[k] for k in ('status', 'bytes', 'pages') if k in r}), flush=True)
with open(OUT / 'direct_pdf_downloads.jsonl', 'w', encoding='utf8') as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + '\n')
