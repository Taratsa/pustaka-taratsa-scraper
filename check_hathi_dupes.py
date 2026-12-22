#!/usr/bin/env python3
"""Ask Pustaka's webcheck API whether any of the 61 volumes already exist.

Checks the full title and, when it differs, the title without the enumeration
suffix, because a serial may be catalogued under the bare series title.
Writes output/logosid_1998/hathi_dupe_check.json.
"""
import json
import sys
import time
import unicodedata
import urllib.parse
from pathlib import Path

import requests

BASE = 'https://pustaka.taratsa.id'
COOKIE = Path('/home/xx/.hermes/skills/productivity/pustaka-taratsa-upload/cookies.env')
ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/logosid_1998')
OUT = ROOT / 'hathi_dupe_check.json'


def fold(text):
    """ASCII-fold for the query, the same way the upload path stores titles."""
    text = unicodedata.normalize('NFKD', text)
    text = ''.join(c for c in text if not unicodedata.combining(c))
    text = (text.replace('\u2019', "'").replace('\u2018', "'")
                .replace('\u201c', '"').replace('\u201d', '"')
                .replace('\u2014', '-').replace('\u2013', '-'))
    return ' '.join(text.split())


def session():
    values = {}
    for line in COOKIE.read_text().splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.split('=', 1)
            values[k.strip()] = v.strip()
    s = requests.Session()
    s.headers['User-Agent'] = 'Hermes-Upload/1.0'
    for k in ('cf_clearance', 'session', 'remember_token'):
        if values.get(k):
            s.cookies.set(k, values[k], domain='.taratsa.id', path='/')
            s.cookies.set(k, values[k], domain='pustaka.taratsa.id', path='/')
    if s.get(BASE + '/', timeout=30).status_code != 200:
        sys.exit('session check failed')
    return s


def check(s, title):
    q = urllib.parse.urlencode({'title': fold(title), 'format': 'pdf'})
    r = s.get(f'{BASE}/api/webhook/check?{q}', timeout=30)
    r.raise_for_status()
    return r.json()


def main():
    manifest = json.loads((ROOT / 'hathi_upload_manifest.json').read_text())
    s = session()
    results = []
    for m in manifest:
        queries = [m['title']]
        bare = m['title'].split(',')[0].strip() if m.get('enum_chron') else ''
        if bare and bare != m['title'] and len(bare.split()) >= 3:
            queries.append(bare)
        row = {'hathi_id': m['hathi_id'], 'title': m['title'], 'queries': []}
        for q in queries:
            try:
                res = check(s, q)
            except Exception as exc:
                row['queries'].append({'query': q, 'error': str(exc)})
                continue
            row['queries'].append({
                'query': q,
                'count': res.get('count'),
                'exact_match': res.get('exact_match'),
                'found': res.get('found'),
                'partial': res.get('partial'),
                'titles': [x.get('title') for x in (res.get('results') or [])][:4],
            })
            time.sleep(0.4)
        results.append(row)
        first = row['queries'][0]
        flag = 'EXISTS' if first.get('exact_match') else ('partial' if first.get('count') else 'new')
        print(f"{flag:<8} {m['hathi_id']:<22} {m['title'][:70]}")
        for q in row['queries'][1:]:
            if q.get('count'):
                print(f"         bare-title hit: {q['query']!r} -> {q['titles']}")
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=1) + '\n')
    new = sum(1 for r in results if not r['queries'][0].get('exact_match'))
    print(f'\nwrote {OUT}: {len(results)} checked, {new} not already present as exact matches')


if __name__ == '__main__':
    main()
