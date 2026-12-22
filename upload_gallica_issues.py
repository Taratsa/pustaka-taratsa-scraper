#!/usr/bin/env python3
"""Embed BnF/Gallica metadata into the downloaded issue PDFs and upload to Pustaka Taratsa.

Dedupe layers, in order:
  1. local Taratsa index: normalised title, any format (catches an EPUB-only hold)
  2. live check API: exact title + PDF present
  3. pdf sha256 already uploaded in this run

Titles keep Unicode. Author and publisher are folded to ASCII (the app silently
rejects non-ASCII creators and normalises accented publishers into collisions).
"""
import json, os, re, sys, time, shutil, hashlib, fcntl, unicodedata, collections, argparse
from pathlib import Path

sys.path.insert(0, '/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
from pustaka.pdf import embed_pdf_metadata
import importlib.util

spec = importlib.util.spec_from_file_location('u', '/home/xx/data/apps/marxists-upload/upload_marxists.py')
u = importlib.util.module_from_spec(spec)
spec.loader.exec_module(u)

import requests

BASE = 'https://pustaka.taratsa.id'
UA = 'Hermes-Upload/1.0'


def make_session():
    """Session for the canonical host. /upload is dead on this fork; the live
    route is POST /api/webhook/upload (CSRF-exempt, multipart field `file`)."""
    s = requests.Session()
    s.headers['User-Agent'] = UA
    env = u.ENV
    for k in ('cf_clearance', 'session', 'remember_token'):
        s.cookies.set(k, env[k], domain='.taratsa.id')
        if k != 'cf_clearance':
            s.cookies.set(k, env[k], domain='pustaka.taratsa.id')
    return s


def api_upload(s, path):
    with open(path, 'rb') as fh:
        r = s.post(BASE + '/api/webhook/upload',
                   files={'file': (path.name, fh, 'application/pdf')},
                   timeout=600)
    m = re.search(r'"book_id"\s*:\s*(\d+)', r.text or '')
    if m:
        return r.status_code, m.group(1), (r.text or '')[:300]
    m = re.search(r'/book/(\d+)', r.text or '')
    return r.status_code, (m.group(1) if m else None), (r.text or '')[:300]

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/logosid_1998')
GAL = ROOT / 'gallica'
EMB = GAL / 'embedded'
EMB.mkdir(parents=True, exist_ok=True)
RES = GAL / 'upload_result.json'
LOG = GAL / 'upload.log'
INDEX = '/home/xx/data/perpusnas-opac/loc28/taratsa_index.jsonl'
PLAN = ROOT / 'gallica_upload_plan.json'
OAI = ROOT / 'gallica_oai_metadata.json'
DATES = ROOT / 'gallica_oai_dates.json'

MONTHS = ['Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli',
          'Agustus', 'September', 'Oktober', 'November', 'Desember']


def log(m):
    line = f'{time.strftime("%H:%M:%S")} {m}'
    print(line, flush=True)
    with open(LOG, 'a') as f:
        f.write(line + '\n')


def norm(s):
    s = unicodedata.normalize('NFKD', s or '').lower()
    s = re.sub(r'[^\w\s]', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def fold(s):
    s = (s or '').replace('\u2019', "'").replace('\u2018', "'")
    s = s.replace('\u2013', '-').replace('\u2014', '-').replace('\u0153', 'oe')
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii')


def clean_author(c):
    a = (c or '').strip()
    a = re.sub(r'\.?\s*(Auteur|Autrice) du texte.*$', '', a, flags=re.I)
    a = a.strip(' ./;')
    return fold(a) or None


def clean_publisher(ps):
    for p in ps or []:
        p = (p or '').strip()
        if p:
            return fold(p)[:120]
    return None


def id_date(d):
    m = re.match(r'(\d{4})-(\d{2})-(\d{2})', str(d or ''))
    if not m:
        return None, None
    y, mo, dd = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return m.group(0), f'{dd} {MONTHS[mo-1]} {y}'


def build_meta(ark, plan_rec, oai_rec, dat_rec):
    bnf_title = (dat_rec.get('bnf_title') or '').strip().rstrip(':').strip()
    bnf_title = re.sub(r'\s+', ' ', bnf_title) or '(tanpa judul)'
    iso, fr = id_date(dat_rec.get('bnf_date'))
    langka = plan_rec.get('title') or ''
    title = f'{bnf_title} ({fr})' if fr else bnf_title
    desc = (f'Pindaian lengkap terbitan {bnf_title}, {fr}. '
            f'Sumber digital: Gallica, Bibliotheque nationale de France ({plan_rec["gallica_url"]}).')
    if langka and norm(langka) not in norm(bnf_title):
        desc += f' Memuat artikel yang dikatalogkan Langka sebagai "{langka}" ({", ".join(plan_rec["logos_ids"])}).'
    return {
        'title': title[:240],
        'author': clean_author((oai_rec.get('creator') or [None])[0]),
        'publisher': clean_publisher(oai_rec.get('publisher')),
        'date': iso,
        'description': desc,
        'subject': 'Pers Prancis; Indonesia; Gallica BnF',
        'keywords': 'Indonesia; pers Prancis; sejarah Indonesia; Gallica; BnF',
        'source_url': plan_rec['gallica_url'],
    }


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--watch', action='store_true', help='keep polling index.json for new PDFs')
    ap.add_argument('--arks', nargs='*')
    args = ap.parse_args()

    fh = open('/tmp/gallica-upload.lock', 'w')
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log('lock held; exit')
        return

    plan = {r['gallica_id']: r for r in json.load(open(PLAN))['records']}
    oai = {r['id']: r for r in json.load(open(OAI))['records']}
    dat = {r['ark']: r for r in json.load(open(DATES))}

    idx = collections.defaultdict(list)
    for line in open(INDEX):
        r = json.loads(line)
        idx[norm(r['title'])].append((r['book_id'], r.get('formats') or [], norm(r.get('author'))))

    results = json.load(open(RES)) if RES.exists() else []
    done = {r['ark'] for r in results if r['status'] in ('ok', 'UNVERIFIED', 'SKIP-exists', 'SKIP-hold-any-format')}
    seen = {r['sha256']: r.get('book') for r in results if r.get('sha256') and r['status'] == 'ok'}

    s = make_session()
    idle = 0
    while True:
        index = json.load(open(GAL / 'index.json')) if (GAL / 'index.json').exists() else {}
        todo = [a for a in index if (not args.arks or a in args.arks) and a not in done]
        if not todo:
            if not args.watch or len(index) >= len(plan) or idle > 40:
                break
            idle += 1
            time.sleep(60)
            continue
        idle = 0
        for ark in todo:
            ent = index[ark]
            pdf = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper') / ent['pdf_path']
            if not pdf.exists():
                continue
            # Over-cap files: upload a compressed copy (originals stay untouched).
            comp = GAL / 'compressed' / f'{ark}.pdf'
            if comp.exists():
                pdf = comp
            meta = build_meta(ark, plan[ark], oai.get(ark, {}), dat.get(ark, {}))
            title = meta['title']
            ent.update({'bnf_title': title, 'author': meta['author'], 'publisher': meta['publisher'],
                        'date': meta['date'], 'sha256': sha256(pdf)})
            log(f'{ark} {title[:70]} | {meta["date"]} | {meta["author"]}')

            local = idx.get(norm(title), [])
            same_author = [b for b, f, a in local if a == norm(meta['author'])]
            status, book = None, None
            if ent['sha256'] in seen:
                status, book = 'SKIP-identical', seen[ent['sha256']]
            elif same_author:
                status, book = 'SKIP-hold-any-format', same_author[0]
            else:
                d = None
                for a in range(4):
                    try:
                        r = s.get(BASE + '/api/webhook/check', params={'title': title, 'format': 'pdf'}, timeout=90)
                        if r.status_code == 200:
                            d = r.json()
                            break
                        log(f'{ark} check HTTP {r.status_code} (retry)')
                    except Exception as e:
                        log(f'{ark} check {type(e).__name__} (retry)')
                    time.sleep(6 + 4 * a)
                if d is None:
                    status = 'CHECK-FAILED'
                else:
                    hits = [x for x in d.get('results', []) if x.get('exact_match') and x.get('has_format')]
                    if hits:
                        status, book = 'SKIP-exists', hits[0]['book_id']

            if status:
                ent.update(status=status, book=book)
                log(f'{ark} {status} /book/{book}')
            else:
                dst = EMB / f'{ark}.pdf'
                if not dst.exists():
                    shutil.copy(pdf, dst)
                    embed_pdf_metadata(str(dst), title=title, author=meta['author'], publisher=meta['publisher'],
                                       publication_date=meta['date'] or '', subject=meta['subject'],
                                       keywords=meta['keywords'], description=meta['description'])
                code, bid, txt = api_upload(s, dst)
                book = int(bid) if bid else None
                if code == 200 and book:
                    time.sleep(4)
                    ok = False
                    page = None
                    for a in range(3):
                        try:
                            d2 = s.get(BASE + '/api/webhook/check',
                                       params={'title': title, 'format': 'pdf'}, timeout=90).json()
                            hits = [x for x in d2.get('results', [])
                                    if x.get('book_id') == book and x.get('exact_match') and x.get('has_format')]
                            rd = s.get(f'{BASE}/read/{book}/pdf', timeout=90, stream=True)
                            readable = rd.status_code == 200
                            rd.close()
                            ok = bool(hits) and readable
                            if ok:
                                break
                        except Exception:
                            pass
                        time.sleep(6)
                    try:
                        page = s.get(f'{BASE}/book/{book}/', timeout=60, allow_redirects=False).status_code
                    except Exception:
                        page = None
                    ent.update(status='ok' if ok else 'UNVERIFIED', book=book, page_status=page)
                    if ok:
                        seen[ent['sha256']] = book
                    log(f'{ark} {ent["status"]} /book/{book} page={page}')
                else:
                    ent.update(status='NOT-SAVED', code=code, resp=(txt or '')[:150])
                    log(f'{ark} NOT-SAVED {code} {(txt or "")[:90]}')

            done.add(ark)
            ent['ark'] = ark
            results = [r for r in results if (r.get('ark') or r.get('gallica_id')) != ark] + [ent]
            json.dump(results, open(RES, 'w'), ensure_ascii=False, indent=1)
            time.sleep(1.2)

    log('--- done ' + str(dict(collections.Counter(r['status'] for r in json.load(open(RES))))))


if __name__ == '__main__':
    main()
