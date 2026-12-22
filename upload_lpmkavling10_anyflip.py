#!/usr/bin/env python3
"""Upload the rebuilt LPM Kavling 10 AnyFlip PDFs to Pustaka Taratsa.

Gates per file: flock (one runner) -> resume ledger -> exact-title+pdf check
(non-200 = unchecked, retried, never "missing") -> POST /api/webhook/upload ->
on 524/5xx re-run the title check (the record is often created anyway) ->
verify /read/<id>/pdf == 200 and /show/<id>/pdf sha256 == local sha256.
Local PDF and its cached page images are deleted only after the hash matches.
"""
from __future__ import annotations
import argparse, fcntl, hashlib, json, shutil, time
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'output/lpmkavling10'
BUILD = OUT / 'anyflip_rebuild.jsonl'
LOG = OUT / 'anyflip_upload.jsonl'
LOCK = OUT / 'anyflip_upload.lock'
BASE = 'https://pustaka.taratsa.id'
UA = 'Hermes-Upload/1.0'


def session() -> requests.Session:
    s = requests.Session(); s.headers['User-Agent'] = UA
    p = Path.home() / '.hermes/skills/productivity/pustaka-taratsa-upload/cookies.env'
    for line in p.read_text().splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.split('=', 1)
            for dom in ('.taratsa.id', 'pustaka.taratsa.id'):
                s.cookies.set(k.strip(), v.strip(), domain=dom)
    return s


def check(s: requests.Session, title: str) -> dict:
    for a in range(5):
        r = s.get(BASE + '/api/webhook/check', params={'title': title, 'format': 'pdf'}, timeout=60)
        if r.status_code == 200:
            return r.json()
        time.sleep(10 * (a + 1))
    raise RuntimeError(f'check HTTP {r.status_code}')


def exact(d: dict):
    for x in d.get('results') or []:
        fmts = {str(f).lower() for f in (x.get('formats') or [])}
        if x.get('exact_match') and ('pdf' in fmts or x.get('has_format') is True):
            return x
    return None


def live_sha(s: requests.Session, bid) -> tuple[int, str] | None:
    r = s.get(f'{BASE}/show/{bid}/pdf', stream=True, timeout=300)
    try:
        if r.status_code != 200 or b'pdf' not in r.headers.get('content-type', '').lower().encode():
            return None
        h = hashlib.sha256(); n = 0
        for c in r.iter_content(1 << 20):
            h.update(c); n += len(c)
        return n, h.hexdigest()
    finally:
        r.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--sleep', type=float, default=4.0)
    ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args()
    lock = LOCK.open('w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print('another uploader holds the lock'); return
    built = {}
    for l in BUILD.read_text().splitlines():
        if l.strip():
            r = json.loads(l)
            if r.get('status') == 'built':
                built[r['key']] = r
    done = {}
    if LOG.exists():
        for l in LOG.read_text().splitlines():
            if l.strip():
                r = json.loads(l); done[r['key']] = r
    queue = [r for k, r in built.items() if done.get(k, {}).get('status') not in ('uploaded', 'exists', 'unverified')]
    if a.limit:
        queue = queue[:a.limit]
    print(f'built={len(built)} prior={len(done)} queue={len(queue)}', flush=True)
    s = session()
    with LOG.open('a', encoding='utf-8') as lg:
        for n, row in enumerate(queue, 1):
            p = Path(row['path']); rec = {'key': row['key'], 'title': row['title'], 'sha256': row['sha256'],
                                           'bytes': row['bytes'], 'pages': row['pages'], 'ts': time.strftime('%Y-%m-%dT%H:%M:%S')}
            try:
                if not p.exists():
                    raise RuntimeError('local PDF missing')
                ex = exact(check(s, row['title']))
                if ex:
                    rec.update(status='exists', book_id=ex.get('book_id'))
                    print(f'[{n}/{len(queue)}] EXISTS {ex.get("book_id")} {row["title"]}', flush=True)
                else:
                    bid = None; err = None
                    with p.open('rb') as fh:
                        r = s.post(BASE + '/api/webhook/upload', files={'file': (p.name, fh, 'application/pdf')}, timeout=1800)
                    try: body = r.json()
                    except ValueError: body = {'text': r.text[:200]}
                    if r.status_code == 200 and isinstance(body, dict) and body.get('book_id'):
                        bid = body['book_id']
                        rec['echo'] = {k: body.get(k) for k in ('title', 'author', 'publisher', 'pubdate', 'languages', 'tags')}
                    else:
                        err = f'upload HTTP {r.status_code} {str(body)[:120]}'
                        if 'database is locked' in str(body):
                            time.sleep(20)
                        else:
                            time.sleep(30)
                        again = exact(check(s, row['title']))   # created despite the error?
                        if again:
                            bid = again.get('book_id'); rec['note'] = f'landed despite: {err}'
                    if not bid:
                        raise RuntimeError(err or 'no book_id')
                    st = None
                    for _ in range(4):
                        v = s.get(f'{BASE}/read/{bid}/pdf', timeout=120, stream=True); st = v.status_code; v.close()
                        if st in (200, 301): break
                        time.sleep(5)
                    got = live_sha(s, bid)
                    ok = bool(got) and got[1] == row['sha256'] and got[0] == row['bytes']
                    rec.update(book_id=bid, read_http=st, live_bytes=got[0] if got else None,
                               live_sha256=got[1] if got else None, hash_match=ok,
                               status='uploaded' if ok else 'unverified')
                    print(f'[{n}/{len(queue)}] {rec["status"].upper()} {bid} read={st} hash={ok} {row["title"]}', flush=True)
                    if ok:
                        p.unlink(missing_ok=True)
                        shutil.rmtree(OUT / 'downloads' / row['key'].replace('/', '_'), ignore_errors=True)
                lg.write(json.dumps(rec, ensure_ascii=False) + '\n'); lg.flush()
            except Exception as e:
                rec.update(status='failed', error=repr(e)[:300])
                lg.write(json.dumps(rec, ensure_ascii=False) + '\n'); lg.flush()
                print(f'[{n}/{len(queue)}] FAILED {row["title"]} {rec["error"]}', flush=True)
                if 'HTTP 401' in rec['error'] or 'HTTP 403' in rec['error']:
                    print('auth failure; stopping'); break
            time.sleep(a.sleep)
    print('done', flush=True)


if __name__ == '__main__':
    main()
