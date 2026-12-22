#!/usr/bin/env python3
"""Upload and verify one OAPEN EPUB in Taratsa."""
from __future__ import annotations

import html
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

import requests

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT = ROOT / 'output' / 'oapen_118572'
EPUB = OUT / 'downloads' / '9789048580323.epub'
LOG = OUT / 'upload_log.jsonl'
BASE = 'https://pustaka.taratsa.id'
UA = 'Hermes-Upload/1.0'
TITLE = 'Tales of Violence: Dutch Management of Information in the Indonesian War of Independence, 1945-1949'
AUTHOR = 'Remco Raben & Peter Romijn'
PUBLISHER = 'Amsterdam University Press'
DATE = '2026-01-01'
SOURCE = 'https://library.oapen.org/handle/20.500.12657/118572'
RIGHTS = 'CC BY-NC-ND 4.0'
DESCRIPTION = (
    'OAPEN record: Tales of Violence: Dutch Management of Information in the Indonesian War of Independence, 1945-1949. '
    'Authors: Remco Raben; Peter Romijn. Contributors: Maarten van der Bent; Anne van Mourik. '
    'Amsterdam University Press, 2026. ISBN 9789048580323; DOI 10.5117/9789463726986. '
    '592 pages. Language: English. Licence: CC BY-NC-ND 4.0. '
    f'Sumber: {SOURCE}'
)


def load_cookies():
    path = Path.home() / '.hermes/skills/productivity/pustaka-taratsa-upload/cookies.env'
    out = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            out[k.strip()] = v.strip()
    return out


def session():
    s = requests.Session()
    s.headers['User-Agent'] = UA
    for k, v in load_cookies().items():
        s.cookies.set(k, v, domain='.taratsa.id')
        s.cookies.set(k, v, domain='pustaka.taratsa.id')
    return s


def check(s, title, fmt='epub'):
    r = s.get(BASE + '/api/webhook/check', params={'title': title, 'format': fmt}, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f'check HTTP {r.status_code}: {r.text[:200]}')
    d = r.json()
    return d, r.url


def exact_ids(d):
    ids = []
    for x in d.get('results', []):
        fmts = [str(f).lower() for f in (x.get('formats') or [])]
        has_fmt = bool(x.get('has_format')) or any(fmt in f for f in fmts)
        if x.get('exact_match') and has_fmt:
            ids.append(int(x['book_id']))
    return sorted(set(ids))


def norm(v):
    v = html.unescape(v or '')
    v = v.translate(str.maketrans({'–':'-','—':'-','“':'"','”':'"','’':"'"}))
    v = unicodedata.normalize('NFKD', v)
    v = ''.join(c for c in v if not unicodedata.combining(c))
    return re.sub(r'\s+', ' ', re.sub(r'[^0-9A-Za-z]+', ' ', v)).strip().lower()


def page_meta(s, bid):
    last = None
    for attempt in range(10):
        r = s.get(f'{BASE}/book/{bid}/', timeout=60, allow_redirects=True)
        last = r
        if r.status_code == 200:
            r.encoding = 'utf-8'
            t = r.text
            def prop(p):
                m = re.search(rf'property="{re.escape(p)}"\s+content="([^"]*)"', t)
                return html.unescape(m.group(1)) if m else ''
            title = ''
            m = re.search(r'<h1[^>]*>(.*?)</h1>', t, re.S)
            if m:
                title = html.unescape(re.sub(r'<[^>]+>', '', m.group(1))).strip()
            authors = re.findall(r'property="book:author" content="([^"]*)"', t)
            formats = sorted(set(re.findall(rf'/read/{bid}/([a-z0-9]+)', t)))
            return {'http': 200, 'url': r.url, 'title': title, 'authors': authors,
                    'publisher': prop('book:publisher'), 'date': prop('book:release_date'),
                    'formats': formats, 'source_present': SOURCE in html.unescape(t)}
        time.sleep(15)
    return {'http': last.status_code if last else None, 'url': last.url if last else '',
            'title': '', 'authors': [], 'publisher': '', 'date': '', 'formats': [],
            'source_present': False}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if not EPUB.exists():
        raise SystemExit(f'missing {EPUB}')
    s = session()
    pre, check_url = check(s, TITLE, 'epub')
    pre_ids = exact_ids(pre)
    print('precheck', json.dumps({'url': check_url, 'count': pre.get('count'), 'exact_epub_ids': pre_ids}, ensure_ascii=False))
    if pre_ids:
        print('already exists; not uploading')
        return 0
    with EPUB.open('rb') as fh:
        r = s.post(BASE + '/api/webhook/upload', files={'file': ('9789048580323.epub', fh, 'application/epub+zip')}, timeout=600)
    try:
        body = r.json()
    except Exception:
        body = r.text[:500]
    print('upload', r.status_code, json.dumps(body, ensure_ascii=False) if isinstance(body, dict) else body)
    bid = body.get('book_id') if isinstance(body, dict) else None
    if not bid:
        raise SystemExit('upload did not return book_id')
    bid = int(bid)
    # Database truth first, then live page.
    for i in range(10):
        time.sleep(10)
        d, u = check(s, TITLE, 'epub')
        ids = exact_ids(d)
        print('postcheck', i + 1, ids)
        if bid in ids:
            break
    meta = page_meta(s, bid)
    print('page', json.dumps(meta, ensure_ascii=False))
    row = {'title': TITLE, 'book_id': bid, 'status': 'uploaded' if bid in ids else 'unverified',
           'http': r.status_code, 'response': body, 'precheck': pre, 'postcheck': d,
           'page': meta, 'source': SOURCE, 'rights': RIGHTS}
    with LOG.open('a', encoding='utf-8') as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + '\n')
    required = [norm(meta['title']) == norm(TITLE), any(norm(AUTHOR.split(' & ')[0]) in norm(a) or norm(a) in norm(AUTHOR) for a in meta['authors']),
                norm(meta['publisher']) == norm(PUBLISHER), meta['date'].startswith('2026'), 'epub' in meta['formats'], meta['source_present']]
    print('verification', json.dumps({'book_id': bid, 'all': all(required), 'checks': required}, ensure_ascii=False))
    return 0 if all(required) else 1


if __name__ == '__main__':
    raise SystemExit(main())
