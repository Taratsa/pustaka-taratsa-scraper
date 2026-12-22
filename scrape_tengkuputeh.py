#!/usr/bin/env python3
"""Download tengkuputeh.com e-book PDFs resolved via the WP media API (robots allows)."""
import json, time, hashlib, sys, urllib.parse
from pathlib import Path
import requests

OUT = Path('output/tengkuputeh'); FILES = OUT/'files'; FILES.mkdir(exist_ok=True)
UA = {'User-Agent': 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'}
media = json.load(open(OUT/'media.json'))
LOG = OUT/'download_manifest.jsonl'
done = {}
if LOG.exists():
    for l in LOG.read_text().splitlines():
        if l.strip():
            d = json.loads(l); done[d['att_id']] = d
with LOG.open('a') as lg:
    for i, m in enumerate(media, 1):
        aid = m['att_id']
        if aid in done and done[aid].get('status') == 'ok':
            continue
        rec = {'att_id': aid, 'n': m['n'], 'label': m['label'], 'url': m.get('source_url')}
        if not m.get('source_url'):
            rec.update(status='source_file_missing', note=f"media API HTTP {m.get('status')}")
            lg.write(json.dumps(rec, ensure_ascii=False)+'\n'); lg.flush(); print(i, 'MISSING', m['label'][:60], flush=True); continue
        name = urllib.parse.unquote(m['source_url'].rsplit('/', 1)[1])
        dst = FILES/f'{aid}_{name}'; part = dst.with_suffix('.part')
        try:
            r = requests.get(m['source_url'], headers=UA, timeout=300, stream=True)
            if r.status_code != 200:
                rec.update(status='failed', http=r.status_code); r.close()
            else:
                h = hashlib.sha256(); n = 0
                with part.open('wb') as f:
                    for ch in r.iter_content(1 << 16):
                        f.write(ch); h.update(ch); n += len(ch)
                cl = r.headers.get('Content-Length')
                with part.open('rb') as f: magic = f.read(5)
                if magic != b'%PDF-' or (cl and int(cl) != n):
                    rec.update(status='invalid', bytes=n, content_length=cl, magic=magic.decode('latin1')); part.unlink(missing_ok=True)
                else:
                    part.rename(dst); rec.update(status='ok', file=str(dst), bytes=n, sha256=h.hexdigest())
        except Exception as e:
            rec.update(status='failed', error=repr(e)[:160])
        lg.write(json.dumps(rec, ensure_ascii=False)+'\n'); lg.flush()
        print(i, len(media), rec['status'], rec.get('bytes'), m['label'][:55], flush=True)
        time.sleep(1.5)
print('done')
