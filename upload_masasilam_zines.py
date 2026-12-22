#!/usr/bin/env python3
"""Upload the 7 new MasasilaM zine EPUBs with exact dedupe + byte verification."""
from __future__ import annotations
import fcntl, hashlib, html, importlib.util, json, re, time, zipfile
from pathlib import Path

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT = ROOT / 'output/masasilam/zines'
LOG = OUT / 'upload_manifest.jsonl'
spec = importlib.util.spec_from_file_location('u', ROOT / 'upload_kaoem.py')
u = importlib.util.module_from_spec(spec); assert spec.loader; spec.loader.exec_module(u)

NEW_IDS = [33, 32, 31, 30, 29, 28, 27]   # 19 (Bintang Merah) already live as /book/4597


def opf_title(p: Path) -> str:
    with zipfile.ZipFile(p) as z:
        name = next(n for n in z.namelist() if n.endswith('.opf'))
        t = z.read(name).decode('utf8', 'replace')
    return html.unescape(re.sub(r'<[^>]+>', '', re.search(r'<dc:title\b[^>]*>(.*?)</dc:title>', t, re.S).group(1))).strip()


def exact_epub(d):
    for x in d.get('results', []) or []:
        if x.get('exact_match') and (x.get('has_format') is True or 'epub' in {str(v).lower() for v in (x.get('formats') or [])}):
            return x


def post(s, p: Path):
    with p.open('rb') as f:
        r = s.post(u.BASE + '/api/webhook/upload', files={'file': (p.name, f, 'application/epub+zip')}, timeout=300)
    try: body = r.json()
    except Exception: body = {'text': r.text[:300]}
    return r.status_code, body


lock = open(OUT / 'upload.lock', 'w'); fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
man = {m['id']: m for m in json.load(open(OUT / 'download_manifest.json'))}
done = {}
if LOG.exists():
    for line in LOG.read_text().splitlines():
        if line.strip():
            r = json.loads(line); done[r['zine_id']] = r
s = u.make_session()
with LOG.open('a') as log:
    for n, zid in enumerate(NEW_IDS, 1):
        if done.get(zid, {}).get('status') in ('uploaded', 'exists'):
            continue
        p = Path(man[zid]['file']); title = opf_title(p)
        rec = {'zine_id': zid, 'title': title, 'path': str(p), 'bytes': p.stat().st_size}
        try:
            ex = None
            for a in range(4):
                try: ex = exact_epub(u.check(s, title)); break
                except Exception as e:
                    if a == 3: raise
                    time.sleep(10 * (a + 1))
            if ex:
                rec.update(status='exists', book_id=ex.get('book_id')); print(n, 'EXISTS', ex.get('book_id'), title, flush=True)
            else:
                code, body = None, None
                for a in range(4):
                    code, body = post(s, p)
                    if code == 200 and isinstance(body, dict) and body.get('book_id'): break
                    if code in (401, 403): raise SystemExit(f'auth/CF block HTTP {code}')
                    time.sleep(20 * (a + 1))
                bid = body.get('book_id') if isinstance(body, dict) else None
                if code != 200 or not bid: raise RuntimeError(f'upload HTTP {code} body={str(body)[:200]}')
                time.sleep(2)
                rd = s.get(f'{u.BASE}/read/{bid}/epub', timeout=120, stream=True); read = rd.status_code; rd.close()
                sh = s.get(f'{u.BASE}/show/{bid}/epub', timeout=300)
                lsha = hashlib.sha256(p.read_bytes()).hexdigest(); ssha = hashlib.sha256(sh.content).hexdigest()
                if read != 200 or sh.status_code != 200 or ssha != lsha:
                    raise RuntimeError(f'verify read={read} show={sh.status_code} sha_equal={ssha == lsha}')
                rec.update(status='uploaded', book_id=bid, read_http=read, show_http=sh.status_code, sha256=lsha,
                           server_title=body.get('title'), server_author=body.get('author'),
                           server_publisher=body.get('publisher'), server_pubdate=body.get('pubdate'),
                           server_lang=body.get('languages'), server_tags=body.get('tags'))
                print(n, 'UPLOADED', bid, '|', body.get('title'), '|', body.get('publisher'), '|', body.get('pubdate'), '|', body.get('languages'), flush=True)
        except SystemExit:
            raise
        except Exception as e:
            rec.update(status='failed', error=repr(e)); print(n, 'FAILED', title, str(e)[:200], flush=True)
        log.write(json.dumps(rec, ensure_ascii=False) + '\n'); log.flush(); time.sleep(3)
print('done')
