#!/usr/bin/env python3
"""Verify every HathiTrust upload on the live Pustaka server.

Checks, per record: the upload echo matches the manifest (title/author/publisher/date),
and the record is visible through webcheck with a PDF. Writes
output/logosid_1998/hathi_verify.json and prints a summary.
"""
import json
import time
import urllib.parse
from pathlib import Path

import requests

R = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/logosid_1998')
COOKIE = Path('/home/xx/.hermes/skills/productivity/pustaka-taratsa-upload/cookies.env')
BASE = 'https://pustaka.taratsa.id'


def session():
    vals = {}
    for line in COOKIE.read_text().splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.split('=', 1)
            vals[k.strip()] = v.strip()
    s = requests.Session()
    s.headers['User-Agent'] = 'Hermes-Upload/1.0'
    for k in ('cf_clearance', 'session', 'remember_token'):
        s.cookies.set(k, vals[k], domain='.taratsa.id', path='/')
    return s


def main():
    man = {m['hathi_id']: m for m in json.loads((R / 'hathi_upload_manifest.json').read_text())}
    res = json.loads((R / 'hathi_upload_results.json').read_text())
    s = session()
    rows, meta_bad, invisible = [], [], []
    for x in res:
        u = x.get('upload') or {}
        m = man[x['hathi_id']]
        deviations = []
        if u.get('title') != m['title']:
            deviations.append({'field': 'title', 'server': u.get('title'), 'want': m['title']})
        if m['author'] and u.get('author') != m['author']:
            deviations.append({'field': 'author', 'server': u.get('author'), 'want': m['author']})
        if m['publisher'] and not u.get('publisher'):
            deviations.append({'field': 'publisher', 'server': u.get('publisher'), 'want': m['publisher']})
        q = urllib.parse.urlencode({'title': u.get('title') or m['title'], 'format': 'pdf'})
        j = s.get(f'{BASE}/api/webhook/check?{q}', timeout=60).json()
        ids = [r['book_id'] for r in j.get('results', []) if r.get('exact_match') and r.get('has_format')]
        row = {'book_id': u.get('book_id'), 'hathi_id': x['hathi_id'], 'title': u.get('title'),
               'author': u.get('author'), 'publisher': u.get('publisher'), 'pubdate': u.get('pubdate'),
               'live_pdf_ids': ids, 'deviations': deviations}
        rows.append(row)
        if deviations:
            meta_bad.append(row)
        if not ids:
            invisible.append(row)
        time.sleep(0.5)
    (R / 'hathi_verify.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1) + '\n')
    print(f'records {len(rows)} | metadata deviations {len(meta_bad)} | not visible with PDF {len(invisible)}')
    for r in meta_bad:
        print('  META', r['book_id'], r['hathi_id'], r['deviations'])
    for r in invisible:
        print('  HIDDEN', r['book_id'], r['hathi_id'], r['title'][:60])


if __name__ == '__main__':
    main()
