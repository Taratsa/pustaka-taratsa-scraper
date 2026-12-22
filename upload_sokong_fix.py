#!/usr/bin/env python3
"""Upload the five SOKONG titles whose first attempt produced no catalogue record.

Verification is by exact-title lookup, never by the id in the upload response:
that id came from the dead old-pustaka host and pointed at unrelated books.
"""
import html
import json
import re
import sys
import time
import unicodedata

import requests

ROOT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
OUT = ROOT + '/output/sokong'
BASE = 'https://pustaka.taratsa.id'
PUNCT = {'\u2018': "'", '\u2019': "'", '\u201c': '"', '\u201d': '"', '\u2013': '-', '\u2014': '-'}


def norm(v):
    v = html.unescape(v or '')
    for a, b in PUNCT.items():
        v = v.replace(a, b)
    v = unicodedata.normalize('NFKD', v)
    v = ''.join(c for c in v if not unicodedata.combining(c))
    v = re.sub(r'[^0-9a-zA-Z]+', ' ', v)
    return re.sub(r'\s+', ' ', v).strip().lower()


def safe_check(s, title, tries=4):
    """check API, tolerating non-JSON/5xx bodies."""
    for i in range(tries):
        try:
            r = s.get(BASE + '/api/webhook/check', params={'title': title, 'format': 'pdf'}, timeout=60)
        except requests.RequestException:
            time.sleep(4 * (i + 1)); continue
        if r.status_code == 200:
            try:
                return r.json()
            except ValueError:
                time.sleep(4 * (i + 1)); continue
        time.sleep(4 * (i + 1))
    return {'results': []}


def main():
    sys.path.insert(0, ROOT)
    from upload_sea import load_cookies
    from upload_ypkp1965 import upload_file

    s = requests.Session()
    s.headers['User-Agent'] = 'Hermes-Upload/1.0'
    for n, v in load_cookies().items():
        s.cookies.set(n, v, domain='.taratsa.id')
        s.cookies.set(n, v, domain='pustaka.taratsa.id')

    rows = json.load(open(OUT + '/manifest_fix.json'))
    prev = set()
    try:
        for line in open(OUT + '/upload_fix_log.jsonl', encoding='utf-8'):
            r = json.loads(line)
            if r.get('status') in ('ok', 'exists'):
                prev.add(r['title'])
    except FileNotFoundError:
        pass
    rows = [r for r in rows if r['title'] not in prev]
    print('remaining', len(rows), flush=True)
    log = open(OUT + '/upload_fix_log.jsonl', 'a', encoding='utf-8')
    results = []
    for i, row in enumerate(rows, 1):
        title = row['title']
        d = safe_check(s, title)
        ex = [x for x in d.get('results', []) if x.get('exact_match') and x.get('has_format')]
        if ex:
            print(i, 'already present', ex[0]['book_id'], title, flush=True)
            results.append({'title': title, 'status': 'exists', 'book_id': ex[0]['book_id']})
            log.write(json.dumps({'title': title, 'status': 'exists', 'book_id': ex[0]['book_id']}) + '\n')
            log.flush()
            continue

        res = upload_file(s, row['file'])
        body = res.get('body')
        print(i, 'POST', res.get('http'), str(body)[:120], title, flush=True)

        # Poll by title until the record appears (lag), then use ITS id.
        found = None
        for _ in range(15):
            time.sleep(8)
            d = safe_check(s, title, tries=2)
            ex = [x for x in d.get('results', []) if x.get('exact_match') and x.get('has_format')]
            if ex:
                found = ex[0]
                break
        if not found:
            print(i, 'NOT VISIBLE BY TITLE AFTER POST', title, flush=True)
            results.append({'title': title, 'status': 'not_created'})
            log.write(json.dumps({'title': title, 'status': 'not_created', 'http': res.get('http')}) + '\n')
            log.flush()
            continue

        bid = int(found['book_id'])
        page = s.get(f'{BASE}/book/{bid}/', timeout=60, allow_redirects=True)
        probs = []
        if page.status_code != 200:
            probs.append(f'http {page.status_code}')
        else:
            t = page.text
            tm = re.search(r'<h1[^>]*>(.*?)</h1>', t, re.S)
            live = html.unescape(re.sub(r'<[^>]+>', '', tm.group(1))).strip() if tm else ''
            if norm(live) != norm(title):
                probs.append(f'title {live!r}')
            au = re.findall(r'property="book:author" content="([^"]*)"', t)
            if not au or norm(row['author']) not in norm(' '.join(au)):
                probs.append(f'author {au!r}')
            pm = re.search(r'property="book:publisher" content="([^"]*)"', t)
            if not pm or norm(pm.group(1)) != norm(row['publisher']):
                probs.append(f'publisher {pm.group(1) if pm else None!r}')
            rd = re.search(r'property="book:release_date" content="([^"]*)"', t)
            if not rd or rd.group(1) != row['date']:
                probs.append(f'date {rd.group(1) if rd else None!r}')
            if 'pdf' not in re.findall(r'/read/\d+/([a-z0-9]+)', t):
                probs.append('pdf missing')
            if row['source_url'] not in html.unescape(t):
                probs.append('source missing')
        status = 'ok' if not probs else 'broken'
        print(i, bid, status, probs, title, flush=True)
        results.append({'title': title, 'status': status, 'book_id': bid, 'problems': probs,
                        'url': page.url})
        log.write(json.dumps(results[-1], ensure_ascii=False) + '\n')
        log.flush()
        time.sleep(3)

    json.dump(results, open(OUT + '/verify_fix.json', 'w'), ensure_ascii=False, indent=1)
    print('done', {s: sum(1 for r in results if r['status'] == s) for s in {r['status'] for r in results}})


if __name__ == '__main__':
    main()
