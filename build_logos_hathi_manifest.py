#!/usr/bin/env python3
"""Create a resumable manifest for the HathiTrust volumes in logos_hathitrust_sources.json."""
import json
import re
import urllib.parse
from pathlib import Path

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/logosid_1998')
SRC = ROOT / 'logos_hathitrust_sources.json'
OUT = ROOT / 'hathitrust_volume_manifest.json'
d = json.loads(SRC.read_text())
vols = {}
missing = []
for r in d['records']:
    if not r.get('hathitrust_source'):
        continue
    u = r.get('source_url') or ''
    q = urllib.parse.urlparse(u)
    qs = urllib.parse.parse_qs(q.query)
    ident = qs.get('id', [None])[0]
    if not ident and '/2027/' in q.path:
        ident = q.path.split('/2027/', 1)[1]
    seq = int(qs['seq'][0]) if qs.get('seq', [''])[0].isdigit() else None
    if not ident:
        missing.append(r['langka_id'])
        continue
    v = vols.setdefault(ident, {
        'hathi_id': ident, 'reader_url': f'https://babel.hathitrust.org/cgi/pt?id={ident}',
        'langka_ids': [], 'titles': [], 'source_urls': [], 'requested_seqs': []
    })
    v['langka_ids'].append(r['langka_id'])
    v['titles'].append(r.get('title', ''))
    v['source_urls'].append(u)
    if seq is not None: v['requested_seqs'].append(seq)
for v in vols.values():
    v['langka_ids'] = sorted(set(v['langka_ids']))
    v['titles'] = list(dict.fromkeys(v['titles']))
    v['source_urls'] = sorted(set(v['source_urls']))
    v['requested_seqs'] = sorted(set(v['requested_seqs']))
result = {'source': str(SRC), 'records': len(d['records']), 'hathitrust_records': d['records_with_hathitrust_source'],
          'unique_volumes': len(vols), 'volumes': sorted(vols.values(), key=lambda x: x['hathi_id']),
          'missing_source_url_langka_ids': missing}
OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
print(json.dumps({'records': len(d['records']), 'hathi_records': d['records_with_hathitrust_source'],
                  'unique_volumes': len(vols), 'missing_source_url': missing, 'output': str(OUT)}, ensure_ascii=False, indent=2))
