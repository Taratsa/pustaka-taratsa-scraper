#!/usr/bin/env python3
"""Write the bounded Delpher/KB access-request manifest; no source fetches."""
from __future__ import annotations
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'output' / 'langka_gerwani'
rows = defaultdict(list)
for line in (OUT / 'source_manifest.jsonl').open(encoding='utf8'):
    r = json.loads(line)
    u = r.get('source_url') or ''
    if 'delpher.nl' not in u and 'resolver.kb.nl' not in u:
        continue
    rows[u].append(r)

out = OUT / 'delpher_access_manifest.jsonl'
with out.open('w', encoding='utf8') as fh:
    for u, group in sorted(rows.items()):
        first = group[0]
        ld = first.get('ld') or {}
        kv = first.get('kv') or {}
        part = ld.get('isPartOf')
        publication = kv.get('Terbitan') or (part.get('name') if isinstance(part, dict) else '')
        fh.write(json.dumps({
            'source_url': u,
            'host': 'delpher.nl' if 'delpher.nl' in u else 'resolver.kb.nl',
            'identifier': u.split('urn=', 1)[1] if 'urn=' in u else '',
            'langka_ids': [x.get('id') for x in group],
            'titles': [x.get('title') or (x.get('ld') or {}).get('name') for x in group],
            'dates': sorted({x.get('date') or (x.get('ld') or {}).get('datePublished') for x in group if x.get('date') or (x.get('ld') or {}).get('datePublished')}),
            'publication': publication,
            'rights_status': 'pending KB/Delpher access and item-level rights review',
            'source_policy': 'api_or_granted_access_only',
        }, ensure_ascii=False) + '\n')
print('records', sum(len(x) for x in rows.values()), 'unique_urls', len(rows), 'manifest', out)
