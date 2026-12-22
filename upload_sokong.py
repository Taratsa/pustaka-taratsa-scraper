#!/usr/bin/env python3
"""Upload the SOKONG! digital publications (PDF) to Pustaka Taratsa."""
from __future__ import annotations

import fcntl
import html
import json
import os
import re
import time
import unicodedata

import requests

ROOT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
OUT = ROOT + '/output/sokong'
MAN = OUT + '/manifest.json'
LOG = OUT + '/upload_log.jsonl'
LOCK = OUT + '/upload.lock'
TMP = OUT + '/upload_tmp'
UA = 'Hermes-Upload/1.0'
BASE = 'https://pustaka.taratsa.id'
FINAL = {'uploaded', 'exists'}


def fold(value: str) -> str:
    value = unicodedata.normalize('NFKD', html.unescape(value or ''))
    value = ''.join(c for c in value if not unicodedata.combining(c))
    value = re.sub(r'[\u2018\u2019]', "'", value)
    value = re.sub(r'[\u201c\u201d]', '"', value)
    value = re.sub(r'[\u2013\u2014]', '-', value)
    return re.sub(r'\s+', ' ', value).strip().lower()


def log(row: dict) -> None:
    row['ts'] = time.strftime('%Y-%m-%dT%H:%M:%S')
    with open(LOG, 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + '\n')


def done() -> dict:
    """slug -> True once ANY log row carries a book_id.

    A row logged `unverified`/`pending_verify` still created a record; re-posting
    it makes a duplicate. Only rows with no book_id (failed/transient) may retry.
    """
    out = {}
    if os.path.exists(LOG):
        for line in open(LOG, encoding='utf-8'):
            try:
                r = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            key = r['slug']
            out[key] = bool(out.get(key)) or bool(r.get('book_id'))
    return out


def session() -> requests.Session:
    from upload_sea import load_cookies
    s = requests.Session()
    s.headers['User-Agent'] = UA
    for n, v in load_cookies().items():
        s.cookies.set(n, v, domain='.taratsa.id')
        s.cookies.set(n, v, domain='pustaka.taratsa.id')
    return s


def check(s, title, fmt='pdf'):
    last = ''
    for i in range(4):
        try:
            r = s.get(BASE + '/api/webhook/check', params={'title': title, 'format': fmt}, timeout=60)
        except requests.RequestException as exc:
            last = str(exc)
            time.sleep(3 * (i + 1))
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code in (429, 500, 502, 503, 504):
            last = f'http {r.status_code}'
            time.sleep(3 * (i + 1))
            continue
        raise RuntimeError(f'check http {r.status_code}: {r.text[:160]}')
    raise RuntimeError(last or 'check retries exhausted')


def exact_format(data, fmt='pdf'):
    for r in data.get('results', []):
        if not r.get('exact_match'):
            continue
        formats = {str(x).lower() for x in (r.get('formats') or [])}
        if r.get('has_format') or fmt in formats:
            return r
    return None


def post(s, path):
    from upload_ypkp1965 import upload_file
    return upload_file(s, path)


def verify(s, book_id, row):
    r = None
    for _ in range(2):
        r = s.get(f'{BASE}/book/{book_id}/', timeout=60, allow_redirects=True)
        if r.status_code == 200:
            break
        time.sleep(8)
    if r is None:
        return ['page none']
    if r.status_code != 200:
        # numeric route lags after creation; treat as pending, sweep later
        return [f'pending_verify http {r.status_code}']
    t = r.text
    problems = []
    tm = re.search(r'<h2 id="title">(.*?)</h2>|<h1[^>]*>(.*?)</h1>', t, re.S)
    title = html.unescape(re.sub(r'<[^>]+>', '', (tm.group(1) or tm.group(2)) if tm else '')).strip()
    if fold(title) != fold(row['title']):
        problems.append(f'title {title!r}')
    authors = re.findall(r'<meta property="book:author" content="([^"]*)"', t)
    if not authors or not all(fold(x) in fold(' '.join(authors)) for x in re.split(r',|&', row['author']) if fold(x)):
        problems.append(f'author {authors!r}')
    pm = re.search(r'<meta property="book:publisher" content="([^"]*)"', t)
    if not pm or fold(pm.group(1)) != fold(row['publisher']):
        problems.append(f'publisher {pm.group(1) if pm else None!r}')
    rd = re.search(r'<meta property="book:release_date" content="([^"]*)"', t)
    if not rd or rd.group(1) != row['date']:
        problems.append(f'date {rd.group(1) if rd else None!r} != {row["date"]!r}')
    if 'pdf' not in re.findall(r'/read/\d+/([a-z0-9]+)', t):
        problems.append('pdf format missing')
    if row['source_url'] not in html.unescape(t):
        problems.append('source URL missing')
    return problems


def main() -> int:
    os.makedirs(TMP, exist_ok=True)
    lock = open(LOCK, 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print('another uploader is running')
        return 0

    rows = json.load(open(MAN, encoding='utf-8'))
    seen = done()
    queue = [r for r in rows if not seen.get(r['slug'])]
    print(f'manifest {len(rows)} final {len(rows) - len(queue)} queue {len(queue)}', flush=True)
    s = session()
    counts = {'uploaded': 0, 'exists': 0, 'failed': 0, 'unverified': 0, 'transient': 0, 'pending_verify': 0}

    for i, row in enumerate(queue, 1):
        try:
            data = check(s, row['title'], 'pdf')
        except Exception as exc:  # noqa: BLE001
            log({'slug': row['slug'], 'title': row['title'], 'status': 'check_transient', 'error': str(exc)})
            counts['transient'] += 1
            print(i, 'CHECK-TRANSIENT', row['title'], flush=True)
            continue
        ex = exact_format(data, 'pdf')
        if ex:
            log({'slug': row['slug'], 'title': row['title'], 'status': 'exists', 'book_id': ex.get('book_id')})
            counts['exists'] += 1
            print(i, 'exists', ex.get('book_id'), row['title'], flush=True)
            continue
        try:
            res = post(s, row['file'])
        except requests.RequestException as exc:
            res = {'http': 0, 'body': str(exc)}
        body = res.get('body')
        bid = body.get('book_id') if isinstance(body, dict) else None
        if res.get('http') != 200 or not bid:
            log({'slug': row['slug'], 'title': row['title'], 'status': 'failed',
                 'http': res.get('http'), 'body': str(body)[:250]})
            counts['failed'] += 1
            print(i, 'FAILED', res.get('http'), str(body)[:120], row['title'], flush=True)
            if res.get('http') in (401, 403):
                break
            continue
        problems = verify(s, int(bid), row)
        if problems and problems[0].startswith('pending_verify'):
            status = 'pending_verify'
        else:
            status = 'uploaded' if not problems else 'unverified'
        log({'slug': row['slug'], 'title': row['title'], 'status': status,
             'book_id': int(bid), 'problems': problems})
        counts[status] += 1
        print(i, bid, status, problems, row['title'][:50], flush=True)
        time.sleep(3)

    print('done', counts, flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
