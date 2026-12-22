#!/usr/bin/env python3
"""Upload the rebuilt SOKONG PDFs, verifying by exact-title lookup."""
import argparse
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


def safe_check(s, title):
    for i in range(4):
        try:
            r = s.get(BASE + '/api/webhook/check', params={'title': title, 'format': 'pdf'}, timeout=60)
            if r.status_code == 200:
                return r.json()
        except requests.RequestException:
            pass
        time.sleep(4 * (i + 1))
    return {'results': []}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', default='')
    a = ap.parse_args()
    sys.path.insert(0, ROOT)
    from upload_sea import load_cookies
    from upload_ypkp1965 import upload_file

    s = requests.Session()
    s.headers['User-Agent'] = 'Hermes-Upload/1.0'
    for n, v in load_cookies().items():
        s.cookies.set(n, v, domain='.taratsa.id')
        s.cookies.set(n, v, domain='pustaka.taratsa.id')

    rows = json.load(open(OUT + '/manifest_fix3.json'))
    if a.only:
        rows = [r for r in rows if r['slug'] == a.only]
    out = []
    for i, row in enumerate(rows, 1):
        title = row['title']
        d = safe_check(s, title)
        ex = [x for x in d.get('results', []) if x.get('exact_match') and x.get('has_format')]
        if ex:
            bid = int(ex[0]['book_id'])
            print(i, 'already present', bid, title, flush=True)
        else:
            res = upload_file(s, row['file'])
            body = res.get('body') or {}
            print(i, 'POST', res.get('http'), 'echo title=', str(body.get('title'))[:50],
                  'author=', body.get('author'), flush=True)
            bid = None
            for _ in range(18):
                time.sleep(8)
                d = safe_check(s, title)
                ex = [x for x in d.get('results', []) if x.get('exact_match') and x.get('has_format')]
                if ex:
                    bid = int(ex[0]['book_id'])
                    break
            if bid is None:
                print(i, 'NOT VISIBLE BY TITLE', title, flush=True)
                out.append({'title': title, 'status': 'not_created'})
                continue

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
        out.append({'slug': row['slug'], 'title': title, 'book_id': bid, 'status': status,
                    'problems': probs, 'url': page.url})
        with open(OUT + '/upload_clean_log.jsonl', 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(out[-1], ensure_ascii=False) + '\n')
        time.sleep(4)

    json.dump(out, open(OUT + '/verify_clean.json', 'w'), ensure_ascii=False, indent=1)
    print('done', out)


if __name__ == '__main__':
    main()
