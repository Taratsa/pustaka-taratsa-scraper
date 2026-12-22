#!/usr/bin/env python3
"""Upload Kaoem Telapak prepared PDFs with exact-title dedupe and live verification."""
from __future__ import annotations

import argparse
import fcntl
import json
import time
from pathlib import Path

import requests

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT = ROOT / 'output/kaoemtelapak_publications'
MANIFEST = OUT / 'manifest.jsonl'
PREP = OUT / 'prepare_manifest.jsonl'
LOG = OUT / 'upload_manifest.jsonl'
LOCK = OUT / 'upload.lock'
BASE = 'https://pustaka.taratsa.id'
UA = 'Hermes-Upload/1.0'
CAP = 30_000_000


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding='utf-8').splitlines() if x.strip()]


def latest_by_id(rows: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in rows:
        out[r['source_id']] = r
    return out


def load_cookies() -> dict[str, str]:
    path = Path.home() / '.hermes/skills/productivity/pustaka-taratsa-upload/cookies.env'
    values: dict[str, str] = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.split('=', 1)
            values[k.strip()] = v.strip()
    return values


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers['User-Agent'] = UA
    for k, v in load_cookies().items():
        s.cookies.set(k, v, domain='.taratsa.id')
        s.cookies.set(k, v, domain='pustaka.taratsa.id')
    return s


def check(s: requests.Session, title: str) -> dict:
    r = s.get(BASE + '/api/webhook/check', params={'title': title, 'format': 'pdf'}, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f'check HTTP {r.status_code}: {r.text[:200]}')
    return r.json()


def exact_pdf(result: dict) -> dict | None:
    for item in result.get('results', []) or []:
        formats = {str(v).lower() for v in (item.get('formats') or [])}
        if item.get('exact_match') and (item.get('has_format') is True or 'pdf' in formats):
            return item
    return None


def upload(s: requests.Session, path: Path) -> tuple[int, dict]:
    with path.open('rb') as fh:
        r = s.post(BASE + '/api/webhook/upload',
                   files={'file': (path.name, fh, 'application/pdf')}, timeout=900)
    try:
        body = r.json()
    except ValueError:
        body = {'text': r.text[:400]}
    return r.status_code, body


def verify(s: requests.Session, book_id: int) -> int:
    r = s.get(f'{BASE}/read/{book_id}/pdf', timeout=120, stream=True)
    r.close()
    return r.status_code


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--sleep', type=float, default=3.0)
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    meta = latest_by_id(read_jsonl(MANIFEST))
    prep = latest_by_id([r for r in read_jsonl(PREP) if r.get('status') == 'prepared'])
    prior = {r['source_id']: r for r in read_jsonl(LOG) if r.get('status') in ('uploaded', 'exists')}

    queue = []
    for sid, row in meta.items():
        if sid in prior or sid not in prep:
            continue
        if not row.get('metadata_complete'):
            continue
        path = Path(prep[sid]['path'])
        if not path.is_file():
            raise FileNotFoundError(path)
        size = path.stat().st_size
        if size > CAP:
            raise RuntimeError(f'over upload cap: {path} {size}')
        queue.append((row, path))
    queue.sort(key=lambda t: t[0]['upload_title'].casefold())
    if args.limit:
        queue = queue[:args.limit]
    print(f'manifest={len(meta)} prepared={len(prep)} prior={len(prior)} queue={len(queue)}', flush=True)
    if args.dry_run:
        for row, path in queue[:5]:
            print('DRY', row['source_id'], row['upload_title'][:70], path.stat().st_size, flush=True)
        return

    with LOCK.open('w') as lh:
        try:
            fcntl.flock(lh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print('another uploader is running; exiting', flush=True)
            return
        s = make_session()
        with LOG.open('a', encoding='utf-8') as lg:
            for n, (row, path) in enumerate(queue, 1):
                title = row['upload_title']
                rec = {'source_id': row['source_id'], 'title': title, 'path': str(path)}
                try:
                    existing = exact_pdf(check(s, title))
                    if existing:
                        rec.update(status='exists', book_id=existing.get('book_id'))
                        print(f'{n}/{len(queue)} EXISTS {title} /book/{existing.get("book_id")}', flush=True)
                    else:
                        code, body = upload(s, path)
                        book_id = body.get('book_id') if isinstance(body, dict) else None
                        if code != 200 or not book_id:
                            raise RuntimeError(f'upload HTTP {code} body={body}')
                        v = verify(s, int(book_id))
                        rec.update(status='uploaded', book_id=book_id, http=code, verify_http=v)
                        if v not in (200, 301):
                            raise RuntimeError(f'format verification HTTP {v}')
                        print(f'{n}/{len(queue)} UPLOADED {title} /book/{book_id} verify={v}', flush=True)
                    lg.write(json.dumps(rec, ensure_ascii=False) + '\n')
                    lg.flush()
                except Exception as exc:
                    rec.update(status='failed', error=repr(exc))
                    lg.write(json.dumps(rec, ensure_ascii=False) + '\n')
                    lg.flush()
                    print(f'{n}/{len(queue)} FAILED {title}: {exc}', flush=True)
                    msg = str(exc)
                    if 'database is locked' in msg:
                        time.sleep(20)
                        continue
                    if 'HTTP 401' in msg or 'HTTP 403' in msg:
                        print('session/auth failure; stopping batch', flush=True)
                        break
                    continue
                time.sleep(args.sleep)
    print('done', flush=True)


if __name__ == '__main__':
    main()
