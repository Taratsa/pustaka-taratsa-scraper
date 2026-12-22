#!/usr/bin/env python3
"""Deduplicate the append-only download ledger and mark only final valid files."""
from pathlib import Path
import json,os
p=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/wikisource_indeks_terbitan_berkala/download_manifest.jsonl')
rows=[]
for l in p.read_text().splitlines():
 try: rows.append(json.loads(l))
 except: pass
by={}
for r in rows:
 title=r.get('index_title','')
 if r.get('status')=='ok' and os.path.exists(r.get('downloaded_path','')): by[title]=r
out=''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in by.values())
p.write_text(out)
print('dedup',len(rows),'->',len(by))
