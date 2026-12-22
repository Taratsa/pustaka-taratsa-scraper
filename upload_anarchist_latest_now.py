#!/usr/bin/env python3
"""Upload the ten newest Anarchist Library EPUBs to Pustaka Taratsa."""
from __future__ import annotations

import fcntl
import html
import json
import os
import re
import time
import unicodedata
from pathlib import Path

import requests

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT = ROOT / 'output' / 'anarchist_latest_check'
MAN = OUT / 'manifest.json'
LOG = OUT / 'upload_log.jsonl'
LOCK = OUT / 'upload.lock'
TMP = OUT / 'upload_tmp'
UA = 'Hermes-Upload/1.0'
BASE = 'https://pustaka.taratsa.id'
FINAL = {'uploaded', 'exists'}


def fold(value: str) -> str:
    value = unicodedata.normalize('NFKD', html.unescape(value or ''))
    value = ''.join(c for c in value if not unicodedata.combining(c))
    return re.sub(r'\s+', ' ', value).strip().lower()


def log(row: dict) -> None:
    row['ts'] = time.strftime('%Y-%m-%dT%H:%M:%S')
    with open(LOG, 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + '\n')


def done() -> dict:
    result = {}
    if LOG.exists():
        for line in LOG.read_text(encoding='utf-8').splitlines():
            try:
                row = json.loads(line)
                result[row['slug']] = row
            except Exception:  # noqa: BLE001
                pass
    return result


def session() -> requests.Session:
    from upload_sea import load_cookies

    s = requests.Session()
    s.headers['User-Agent'] = UA
    for name, value in load_cookies().items():
        s.cookies.set(name, value, domain='.taratsa.id')
        s.cookies.set(name, value, domain='pustaka.taratsa.id')
    return s


def check(s: requests.Session, title: str) -> dict:
    last = ''
    for attempt in range(4):
        try:
            r = s.get(
                BASE + '/api/webhook/check',
                params={'title': title, 'format': 'epub'},
                timeout=60,
            )
        except requests.RequestException as exc:
            last = str(exc)
            time.sleep(3 * (attempt + 1))
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code in (429, 500, 502, 503, 504):
            last = f'http {r.status_code}'
            time.sleep(3 * (attempt + 1))
            continue
        raise RuntimeError(f'check http {r.status_code}: {r.text[:160]}')
    raise RuntimeError(last or 'check retries exhausted')


def exact_epub(data: dict) -> dict | None:
    for result in data.get('results', []):
        if not result.get('exact_match'):
            continue
        formats = {str(item).lower() for item in (result.get('formats') or [])}
        if result.get('has_format') or 'epub' in formats:
            return result
    return None


def fold_epub(src: str, dst: str) -> None:
    from upload_ypkp1965 import fold_epub as fold_file, validate_folded

    fold_file(src, dst)
    validate_folded(dst)


def post(s: requests.Session, path: str) -> dict:
    from upload_ypkp1965 import upload_file

    return upload_file(s, path)


def verify(s: requests.Session, book_id: int, row: dict) -> list[str]:
    response = None
    for _ in range(10):
        response = s.get(
            f'{BASE}/book/{book_id}/', timeout=60, allow_redirects=True
        )
        if response.status_code == 200:
            text = response.text
            problems = []
            title_match = re.search(
                r'<h2 id="title">(.*?)</h2>|<h1[^>]*>(.*?)</h1>',
                text,
                re.S,
            )
            title = html.unescape(
                re.sub(
                    r'<[^>]+>',
                    '',
                    (title_match.group(1) or title_match.group(2))
                    if title_match else '',
                )
            ).strip()
            if fold(title) != fold(row['title']):
                problems.append(f'title {title!r}')

            authors = re.findall(
                r'<meta property="book:author" content="([^"]*)"', text
            )
            wanted = {
                fold(item)
                for item in re.split(r',|&|\band\b', row['author'])
                if fold(item)
            }
            got = fold(' '.join(authors))
            if not wanted or not all(item in got for item in wanted):
                problems.append(f'author {authors!r}')

            publisher = re.search(
                r'<meta property="book:publisher" content="([^"]*)"', text
            )
            if not publisher or fold(publisher.group(1)) != fold(row['publisher']):
                problems.append(
                    f'publisher {publisher.group(1) if publisher else None!r}'
                )
            if 'epub' not in re.findall(r'/read/\d+/([a-z0-9]+)', text):
                problems.append('epub missing')
            return problems
        time.sleep(12)
    return [f'page http {response.status_code if response is not None else "none"}']


def main() -> int:
    OUT.mkdir(exist_ok=True)
    TMP.mkdir(exist_ok=True)
    lock = open(LOCK, 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print('another uploader is running')
        return 0

    rows = json.load(open(MAN, encoding='utf-8'))
    previous = done()
    queue = [
        row for row in rows
        if previous.get(row['slug'], {}).get('status') not in FINAL
    ]
    print(
        f'manifest {len(rows)} final {len(rows) - len(queue)} queue {len(queue)}',
        flush=True,
    )
    s = session()
    counts = {'uploaded': 0, 'exists': 0, 'failed': 0, 'unverified': 0}

    for index, row in enumerate(queue, 1):
        try:
            data = check(s, row['title'])
        except Exception as exc:  # noqa: BLE001
            log({
                'slug': row['slug'], 'title': row['title'],
                'status': 'check_transient', 'error': str(exc),
            })
            print(index, 'CHECK-TRANSIENT', row['title'], flush=True)
            continue

        existing = exact_epub(data)
        if existing:
            log({
                'slug': row['slug'], 'title': row['title'], 'status': 'exists',
                'book_id': existing.get('book_id'),
            })
            counts['exists'] += 1
            print(index, 'exists', existing.get('book_id'), row['title'], flush=True)
            continue

        folded = TMP / f"{row['slug']}.epub"
        try:
            fold_epub(row['file'], str(folded))
        except Exception as exc:  # noqa: BLE001
            log({
                'slug': row['slug'], 'title': row['title'], 'status': 'failed',
                'error': f'validate {exc}',
            })
            counts['failed'] += 1
            print(index, 'FAILED-VALIDATION', row['title'], exc, flush=True)
            continue

        try:
            result = post(s, str(folded))
        except requests.RequestException as exc:
            result = {'http': 0, 'body': str(exc)}
        body = result.get('body')
        book_id = body.get('book_id') if isinstance(body, dict) else None
        if result.get('http') != 200 or not book_id:
            log({
                'slug': row['slug'], 'title': row['title'], 'status': 'failed',
                'http': result.get('http'), 'body': str(body)[:250],
            })
            counts['failed'] += 1
            print(index, 'FAILED', result.get('http'), row['title'], flush=True)
            continue

        problems = verify(s, int(book_id), row)
        status = 'uploaded' if not problems else 'unverified'
        log({
            'slug': row['slug'], 'title': row['title'], 'status': status,
            'book_id': int(book_id), 'problems': problems,
        })
        counts[status] += 1
        print(index, book_id, status, problems, row['title'], flush=True)
        time.sleep(3)

    print('done', counts, flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
