#!/usr/bin/env python3
"""Upload the four LPEM Economic Outlook PDFs with exact-title dedupe and live verification."""
from __future__ import annotations
import fcntl, hashlib, json, time
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'output/lpem_economic_outlook'
MAN = OUT / 'prepare_manifest.json'
LOG = OUT / 'upload_manifest.jsonl'
LOCK = OUT / 'upload.lock'
BASE = 'https://pustaka.taratsa.id'
UA = 'Hermes-Upload/1.0'


def cookies() -> dict[str, str]:
    p = Path.home() / '.hermes/skills/productivity/pustaka-taratsa-upload/cookies.env'
    d = {}
    for line in p.read_text().splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.split('=', 1)
            d[k.strip()] = v.strip()
    return d


def session() -> requests.Session:
    s = requests.Session(); s.headers['User-Agent'] = UA
    for k, v in cookies().items():
        s.cookies.set(k, v, domain='.taratsa.id'); s.cookies.set(k, v, domain='pustaka.taratsa.id')
    return s


def exact(d: dict):
    for x in d.get('results', []) or []:
        if x.get('exact_match') and ('pdf' in {str(f).lower() for f in (x.get('formats') or [])}
                                     or x.get('has_format') is True):
            return x
    return None


def main() -> None:
    rows = json.loads(MAN.read_text())
    done = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            if line.strip():
                r = json.loads(line); done[r['title']] = r
    queue = [r for r in rows if done.get(r['title'], {}).get('status') not in ('uploaded', 'exists')]
    print(f'manifest={len(rows)} prior={len(done)} queue={len(queue)}', flush=True)
    s = session()
    with LOCK.open('w') as lh:
        fcntl.flock(lh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with LOG.open('a', encoding='utf-8') as lg:
            for n, row in enumerate(queue, 1):
                p = Path(row['path'])
                rec = {'title': row['title'], 'path': str(p), 'sha256': row['sha256'], 'bytes': row['bytes']}
                try:
                    ex = exact(s.get(BASE + '/api/webhook/check',
                                     params={'title': row['title'], 'format': 'pdf'}, timeout=60).json())
                    if ex:
                        rec.update(status='exists', book_id=ex.get('book_id'))
                        print(n, 'EXISTS', ex.get('book_id'), row['title'], flush=True)
                    else:
                        with p.open('rb') as fh:
                            r = s.post(BASE + '/api/webhook/upload',
                                       files={'file': (p.name, fh, 'application/pdf')}, timeout=1800)
                        try: body = r.json()
                        except ValueError: body = {'text': r.text[:300]}
                        bid = body.get('book_id') if isinstance(body, dict) else None
                        if r.status_code in (502, 504, 520, 522, 524) or (r.status_code == 200 and not bid):
                            # Edge timeout: the origin may still have committed. Re-check by exact title before any retry.
                            time.sleep(20)
                            ex2 = exact(s.get(BASE + '/api/webhook/check',
                                              params={'title': row['title'], 'format': 'pdf'}, timeout=60).json())
                            if ex2:
                                bid = ex2.get('book_id'); body = {'recovered_after_http': r.status_code}
                                r.status_code = 200
                        if r.status_code != 200 or not bid:
                            raise RuntimeError(f'upload HTTP {r.status_code} body={str(body)[:200]}')
                        st = None
                        for _ in range(4):
                            v = s.get(f'{BASE}/read/{bid}/pdf', timeout=120, stream=True)
                            st = v.status_code; v.close()
                            if st in (200, 301): break
                            time.sleep(5)
                        if st not in (200, 301):
                            raise RuntimeError(f'read verify HTTP {st}')
                        rec.update(status='uploaded', book_id=bid, http=r.status_code, read_http=st,
                                   echo={k: body.get(k) for k in ('title', 'author', 'publisher', 'pubdate',
                                                                  'languages', 'description', 'tags')})
                        print(n, 'UPLOADED', bid, 'read=', st, row['title'], flush=True)
                    lg.write(json.dumps(rec, ensure_ascii=False) + '\n'); lg.flush()
                except Exception as exc:
                    rec.update(status='failed', error=repr(exc))
                    lg.write(json.dumps(rec, ensure_ascii=False) + '\n'); lg.flush()
                    print(n, 'FAILED', row['title'], repr(exc)[:300], flush=True)
                    if 'HTTP 401' in str(exc) or 'HTTP 403' in str(exc):
                        print('auth failure; stopping', flush=True); break
                time.sleep(40 if rec.get('status') != 'failed' else 150)
    print('done', flush=True)


if __name__ == '__main__':
    main()
