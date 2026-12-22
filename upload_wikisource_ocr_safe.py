#!/usr/bin/env python3
"""Upload OCR-safe Wikisource derivatives with exact PDF dedupe and verification."""
from __future__ import annotations
import argparse
import fcntl
import json
import time
from pathlib import Path

import requests

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT = ROOT / 'output/wikisource_indeks_terbitan_berkala'
PREP_MANIFEST = OUT / 'prepare_manifest.jsonl'
OCR_MANIFEST = OUT / 'ocr_compression_manifest.jsonl'
LOG = OUT / 'ocr_upload_manifest.jsonl'
LOCK_PATH = OUT / 'upload.lock'
BASE = 'https://pustaka.taratsa.id'
UA = 'Hermes-Upload/1.0'


def load_latest(path: Path, allowed: set[str] | None = None) -> dict[str, dict]:
    rows: dict[str, dict] = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if allowed is None or row.get('status') in allowed:
            rows[row['index_title']] = row
    return rows


def load_cookies() -> dict[str, str]:
    path = Path.home() / '.hermes/skills/productivity/pustaka-taratsa-upload/cookies.env'
    values: dict[str, str] = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip()
    return values


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers['User-Agent'] = UA
    for key, value in load_cookies().items():
        session.cookies.set(key, value, domain='.taratsa.id')
        session.cookies.set(key, value, domain='pustaka.taratsa.id')
    return session


def check(session: requests.Session, title: str) -> dict:
    response = session.get(
        BASE + '/api/webhook/check',
        params={'title': title, 'format': 'pdf'},
        timeout=60,
    )
    if response.status_code != 200:
        raise RuntimeError(f'check HTTP {response.status_code}: {response.text[:240]}')
    return response.json()


def exact_pdf(result: dict) -> dict | None:
    for item in result.get('results', []) or []:
        formats = {str(value).lower() for value in (item.get('formats') or [])}
        if item.get('exact_match') and (item.get('has_format') is True or 'pdf' in formats):
            return item
    return None


def upload(session: requests.Session, path: Path) -> tuple[int, dict]:
    with path.open('rb') as handle:
        response = session.post(
            BASE + '/api/webhook/upload',
            files={'file': (path.name, handle, 'application/pdf')},
            timeout=900,
        )
    try:
        body = response.json()
    except ValueError:
        body = {'text': response.text[:400]}
    return response.status_code, body


def verify(session: requests.Session, book_id: int) -> int:
    response = session.get(f'{BASE}/read/{book_id}/pdf', timeout=120, stream=True)
    response.close()
    return response.status_code


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--sleep', type=float, default=3.0)
    parser.add_argument('--limit', type=int, default=0)
    args = parser.parse_args()

    prep = load_latest(PREP_MANIFEST, {'prepared'})
    ocr = load_latest(OCR_MANIFEST, {'prepared', 'preserved'})
    prior: dict[str, dict] = {}
    if LOG.exists():
        prior = load_latest(LOG, {'uploaded', 'exists'})

    queue = []
    for index_title, ocr_row in ocr.items():
        if index_title in prior:
            continue
        if index_title not in prep:
            raise RuntimeError(f'no source metadata row for {index_title}')
        path = Path(ocr_row['path'])
        if not path.is_file():
            raise FileNotFoundError(path)
        if path.stat().st_size > 30_000_000:
            raise RuntimeError(f'over upload cap: {path}')
        queue.append((prep[index_title], ocr_row, path))
    queue.sort(key=lambda item: item[0]['title'].casefold())
    if args.limit:
        queue = queue[:args.limit]

    print(
        f'prepared={len(prep)} ocr_safe={len(ocr)} prior_final={len(prior)} '
        f'queue={len(queue)}',
        flush=True,
    )

    with LOCK_PATH.open('w', encoding='utf-8') as lock_handle:
        try:
            fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print('another uploader is running; exiting', flush=True)
            return

        session = make_session()
        with LOG.open('a', encoding='utf-8') as log_handle:
            for number, (source, ocr_row, path) in enumerate(queue, 1):
                title = source['title']
                record = {
                    'index_title': source['index_title'],
                    'title': title,
                    'path': str(path),
                    'sha256': ocr_row.get('sha256'),
                    'method': ocr_row.get('method'),
                }
                try:
                    existing = exact_pdf(check(session, title))
                    if existing:
                        record.update(status='exists', book_id=existing.get('book_id'))
                        print(
                            f'{number}/{len(queue)} EXISTS {title} '
                            f'/book/{existing.get("book_id")}',
                            flush=True,
                        )
                    else:
                        status_code, body = upload(session, path)
                        book_id = body.get('book_id') if isinstance(body, dict) else None
                        if status_code != 200 or not book_id:
                            raise RuntimeError(
                                f'upload HTTP {status_code} body={body}'
                            )
                        verify_http = verify(session, int(book_id))
                        record.update(
                            status='uploaded',
                            book_id=book_id,
                            http=status_code,
                            verify_http=verify_http,
                        )
                        if verify_http not in (200, 301):
                            raise RuntimeError(
                                f'format verification HTTP {verify_http}'
                            )
                        print(
                            f'{number}/{len(queue)} UPLOADED {title} '
                            f'/book/{book_id} verify={verify_http}',
                            flush=True,
                        )
                    log_handle.write(json.dumps(record, ensure_ascii=False) + '\n')
                    log_handle.flush()
                except Exception as exc:
                    record.update(status='failed', error=repr(exc))
                    log_handle.write(json.dumps(record, ensure_ascii=False) + '\n')
                    log_handle.flush()
                    print(
                        f'{number}/{len(queue)} FAILED {title}: {exc}',
                        flush=True,
                    )
                    message = str(exc)
                    if 'database is locked' in message:
                        time.sleep(20)
                        continue
                    if 'HTTP 401' in message or 'HTTP 403' in message:
                        print('session/auth failure; stopping batch', flush=True)
                        break
                    continue
                time.sleep(args.sleep)
    print('done', flush=True)


if __name__ == '__main__':
    main()
