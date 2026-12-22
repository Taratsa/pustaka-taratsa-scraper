#!/usr/bin/env python3
"""Repair Wikisource inventory rows that were captured during the parser bug."""
from pathlib import Path
import json, subprocess, sys
p=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/wikisource_indeks_terbitan_berkala/inventory.jsonl')
rows=[]
for line in p.read_text(encoding='utf-8').splitlines():
    try: rows.append(json.loads(line))
    except json.JSONDecodeError: pass
bad=[r for r in rows if r.get('error')]
print('bad rows',len(bad))
# Remove bad rows; main resumable crawler will reprocess them.
good=[r for r in rows if not r.get('error')]
p.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in good),encoding='utf-8')
print('kept',len(good),'removed',len(bad))
