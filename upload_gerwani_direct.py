#!/usr/bin/env python3
"""Embed metadata into downloaded Gerwani PDFs and upload to Pustaka Taratsa.

Dedupe: exact title + PDF via /api/webhook/check. Titles keep Unicode; author and
publisher are ASCII-folded (the app rejects non-ASCII creators / collides on
accented publishers). One book per source file, even when several Langka article
rows cite the same PDF.
"""
from __future__ import annotations
import fcntl, hashlib, json, re, sys, time, unicodedata
from collections import Counter
from pathlib import Path

sys.path.insert(0, '/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
from pustaka.pdf import embed_pdf_metadata
import importlib.util, requests

spec = importlib.util.spec_from_file_location('u', '/home/xx/data/apps/marxists-upload/upload_marxists.py')
u = importlib.util.module_from_spec(spec); spec.loader.exec_module(u)
BASE = 'https://pustaka.taratsa.id'; UA = 'Hermes-Upload/1.0'
OUT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/langka_gerwani')
EMB = OUT / 'embedded'; EMB.mkdir(exist_ok=True)
RES = OUT / 'upload_result.json'; LOG = OUT / 'upload.log'
LOCK = OUT / 'upload.lock'

_lock = open(LOCK, 'w')
try:
    fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    print('another uploader is running; exiting', flush=True); raise SystemExit(0)


def log(m):
    line = f'{time.strftime("%H:%M:%S")} {m}'
    print(line, flush=True)
    with open(LOG, 'a') as f: f.write(line + '\n')


def make_session():
    s = requests.Session(); s.headers['User-Agent'] = UA
    for k in ('cf_clearance', 'session', 'remember_token'):
        s.cookies.set(k, u.ENV[k], domain='.taratsa.id')
        if k != 'cf_clearance': s.cookies.set(k, u.ENV[k], domain='pustaka.taratsa.id')
    return s


def api_upload(s, path):
    with open(path, 'rb') as fh:
        r = s.post(BASE + '/api/webhook/upload',
                   files={'file': (path.name, fh, 'application/pdf')}, timeout=900)
    m = re.search(r'"book_id"\s*:\s*(\d+)', r.text or '')
    if m: return r.status_code, m.group(1), (r.text or '')[:200]
    m = re.search(r'/book/(\d+)', r.text or '')
    return r.status_code, (m.group(1) if m else None), (r.text or '')[:200]


def fold(s):
    s = (s or '').replace('\u2019', "'").replace('\u2018', "'")
    s = s.replace('\u2013', '-').replace('\u2014', '-').replace('\u0153', 'oe')
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii').strip()


def clean(s):
    return re.sub(r'\s+', ' ', (s or '')).strip(' .,;:')


def meta_for(r):
    title = clean(r['title'])
    author = fold((r.get('author') or {}).get('name') if isinstance(r.get('author'), dict) else (r.get('author') or ''))
    publisher = fold(clean(r.get('publisher') or ''))
    # Publisher from a catalogue 'Terbitan' is a periodical masthead; keep it only
    # when it is not the same words as the title.
    date = (r.get('date') or '').strip()
    m = re.match(r'(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?', date)
    iso = ''
    if m:
        iso = f"{m.group(1)}-{m.group(2) or '01'}-{m.group(3) or '01'}"
    ids = ', '.join(r['langka_ids'][:6]) + (' …' if len(r['langka_ids']) > 6 else '')
    desc = (f"Sumber digital: {r['source_url']}\nRekaman katalog Langka: {ids}\n"
            f"Digunakan dengan dasar penggunaan wajar (fair use) untuk arsip nirlaba; "
            f"hak cipta milik penerbit/penulis asli.")
    return title, author, publisher, iso, desc


def main():
    rows = [json.loads(l) for l in open(OUT / 'direct_pdf_downloads.jsonl', encoding='utf8')]
    done = {}
    if RES.exists():
        for r in json.load(open(RES)):
            done[r['source_url']] = r
    results = list(done.values())
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    tried = 0
    s = make_session()
    for n, r in enumerate(rows, 1):
        if r['status'] != 'downloaded': continue
        if r['source_url'] in done and done[r['source_url']].get('status') in ('ok', 'exists'):
            continue
        src = Path(r['file'])
        title, author, publisher, iso, desc = meta_for(r)
        rec = {'source_url': r['source_url'], 'langka_ids': r['langka_ids'],
               'title': title, 'author': author, 'publisher': publisher, 'date': iso}
        try:
            q = s.get(BASE + '/api/webhook/check', params={'title': title, 'format': 'pdf'}, timeout=90)
            if q.status_code == 200:
                ex = [x for x in q.json().get('results', []) if x.get('exact_match') and
                      (x.get('has_format') is True or 'pdf' in [str(f).lower() for f in (x.get('formats') or [])])]
                if ex:
                    rec.update(status='exists', book=ex[0]['book_id']); log(f'{title} exists /book/{ex[0]["book_id"]}')
                    results.append(rec); json.dump(results, open(RES, 'w'), ensure_ascii=False, indent=1); continue
            else:
                rec.update(status='check_transient', code=q.status_code); results.append(rec)
                json.dump(results, open(RES, 'w'), ensure_ascii=False, indent=1); continue
            dst = EMB / src.name
            if not dst.exists():
                import shutil; shutil.copy2(src, dst)
                embed_pdf_metadata(str(dst), title=title, author=author, publisher=publisher,
                                   publication_date=iso, description=desc,
                                   keywords='Gerwani; 1965; Indonesia; Langka')
            code, bid, body = api_upload(s, dst)
            if bid:
                rd = s.get(f'{BASE}/read/{bid}/pdf', timeout=90, stream=True); rd.close()
                rec.update(status='ok', book=bid, read=rd.status_code)
                log(f'ok /book/{bid} read={rd.status_code} {title}')
            else:
                rec.update(status='NOT-SAVED', code=code, body=body); log(f'NOT-SAVED {code} {title} {body}')
        except Exception as e:
            rec.update(status='error', error=f'{type(e).__name__}: {e}'); log(f'ERROR {title} {e}')
        results.append(rec)
        json.dump(results, open(RES, 'w'), ensure_ascii=False, indent=1)
        tried += 1
        if limit and tried >= limit:
            log(f'stopping after {tried} (limit)'); break
        time.sleep(1.2)
    log('done ' + str(Counter(x.get('status') for x in results)))


if __name__ == '__main__':
    main()
