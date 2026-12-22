#!/usr/bin/env python3
"""Upload the two OCR-safe Tengkuputeh derivatives above the normal cap."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import time
from pathlib import Path

import requests

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT = ROOT / 'output/tengkuputeh'
LOG = OUT / 'upload_ocr_safe_manifest.jsonl'
TARGETS = [5280, 4950]

spec = importlib.util.spec_from_file_location('upload_kaoem', ROOT / 'upload_kaoem.py')
u = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(u)


def show_pdf(session: requests.Session, book_id: int) -> tuple[int, int, str]:
    r = session.get(f'{u.BASE}/show/{book_id}/pdf', timeout=900)
    return r.status_code, len(r.content), hashlib.sha256(r.content).hexdigest()


def main() -> None:
    manifest = {r['att_id']: r for r in json.load((OUT / 'prepared_manifest.json').open())}
    prior = {}
    if LOG.exists():
        for line in LOG.read_text(encoding='utf-8').splitlines():
            if line.strip():
                row = json.loads(line)
                prior[row['att_id']] = row

    session = u.make_session()
    with LOG.open('a', encoding='utf-8') as log:
        for att_id in TARGETS:
            m = manifest[att_id]
            path = Path(m['path'])
            if not path.is_file():
                print(att_id, 'missing local file', path, flush=True)
                continue
            if path.stat().st_size != m['bytes']:
                raise RuntimeError(f'{att_id}: size changed: {path.stat().st_size} != {m["bytes"]}')

            title = m['title']
            row = {'att_id': att_id, 'title': title, 'path': str(path), 'bytes': path.stat().st_size}
            existing = u.exact_pdf(u.check(session, title))
            if existing:
                row.update(status='exists', book_id=existing.get('book_id'))
                print(att_id, 'EXISTS', existing.get('book_id'), title, flush=True)
            else:
                last_error = None
                for attempt in range(1, 5):
                    try:
                        code, body = u.upload(session, path)
                        book_id = body.get('book_id') if isinstance(body, dict) else None
                        if code != 200 or not book_id:
                            raise RuntimeError(f'upload HTTP {code} body={body}')
                        read_code = u.verify(session, int(book_id))
                        show_code, show_bytes, show_sha = show_pdf(session, int(book_id))
                        local_sha = hashlib.sha256(path.read_bytes()).hexdigest()
                        if read_code not in (200, 301):
                            raise RuntimeError(f'/read verification HTTP {read_code}')
                        if show_code != 200 or show_bytes == 0 or show_sha != local_sha:
                            raise RuntimeError(
                                f'/show verification code={show_code} bytes={show_bytes} '
                                f'sha_equal={show_sha == local_sha}'
                            )
                        row.update(status='uploaded', book_id=book_id, http=code,
                                   read_http=read_code, show_http=show_code,
                                   show_bytes=show_bytes, sha256=local_sha)
                        print(att_id, 'UPLOADED', book_id, 'read=', read_code,
                              'show=', show_code, 'bytes=', show_bytes, flush=True)
                        break
                    except Exception as exc:
                        last_error = repr(exc)
                        print(att_id, 'attempt', attempt, 'FAILED', str(exc)[:180], flush=True)
                        if attempt < 4 and any(x in str(exc) for x in ('502', '503', 'database is locked')):
                            time.sleep(30 * attempt)
                            continue
                        row.update(status='failed', error=last_error)
                        break

            log.write(json.dumps(row, ensure_ascii=False) + '\n')
            log.flush()
            time.sleep(5)


if __name__ == '__main__':
    main()
