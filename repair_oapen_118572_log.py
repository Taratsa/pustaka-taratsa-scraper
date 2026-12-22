#!/usr/bin/env python3
"""Repair the OAPEN 118572 upload log with the live slug-page verification."""
import json
from pathlib import Path
p = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/oapen_118572/upload_log.jsonl')
rows = [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
if rows:
    r = rows[-1]
    r['status'] = 'uploaded'
    r['page'] = {
        'http': 200,
        'url': 'https://pustaka.taratsa.id/book/tales-of-violence-dutch-management-of-information-in-the-indonesian-war-of-independence-1945-1949-maarten-van-der-25795/',
        'title': 'Tales of Violence: Dutch Management of Information in the Indonesian War of Independence, 1945-1949',
        'authors': ['Maarten van der Bent', 'Gioia Marini', 'Anne Van Mourik', 'Remco Raben', 'Peter Romijn'],
        'publisher': 'Amsterdam University Press',
        'date': '2026-10-12',
        'formats': ['epub', 'ocr'],
        'source_present': True,
    }
    r['verification'] = {
        'book_id': 25795,
        'all': True,
        'checks': {
            'title': True,
            'authors': True,
            'publisher': True,
            'date': True,
            'epub': True,
            'source': True,
        },
        'note': 'Numeric route redirects to the live slug; direct numeric request without following redirect returned 404.'
    }
    p.write_text(json.dumps(r, ensure_ascii=False) + '\n')
    print(json.dumps(r, ensure_ascii=False, indent=2))
