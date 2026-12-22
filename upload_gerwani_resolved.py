#!/usr/bin/env python3
"""Download resolved landing-page PDFs (IA details, VUIR items) and upload them.

Input : resolver_plan.jsonl (rows with pdf_url) + source_manifest.jsonl metadata
Output: files/resolved_*, resolved_downloads.jsonl, resolved_upload_result.json
"""
from __future__ import annotations
import fcntl, hashlib, json, re, sys, time, unicodedata
from collections import Counter
from pathlib import Path

sys.path.insert(0, '/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
from pustaka.pdf import embed_pdf_metadata
import importlib.util, pypdf, requests

spec = importlib.util.spec_from_file_location('u', '/home/xx/data/apps/marxists-upload/upload_marxists.py')
u = importlib.util.module_from_spec(spec); spec.loader.exec_module(u)
BASE = 'https://pustaka.taratsa.id'; UA = 'Hermes-Upload/1.0'
ARCH = 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
OUT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/langka_gerwani')
FILES = OUT / 'files'; EMB = OUT / 'embedded'
FILES.mkdir(exist_ok=True); EMB.mkdir(exist_ok=True)
DL = OUT / 'resolved_downloads.jsonl'; RES = OUT / 'resolved_upload_result.json'
LOCK = OUT / 'upload.lock'
_lock = open(LOCK, 'w')
try:
    fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    print('another uploader is running; exiting', flush=True); raise SystemExit(0)


def log(m):
    print(f'{time.strftime("%H:%M:%S")} {m}', flush=True)


def fold(s):
    s = (s or '').replace('\u2019', "'").replace('\u2018', "'").replace('\u2013', '-').replace('\u2014', '-')
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii').strip()


def clean(s):
    return re.sub(r'\s+', ' ', (s or '')).strip(' .,;:')


def meta_index():
    idx = {}
    for line in open(OUT / 'source_manifest.jsonl', encoding='utf8'):
        r = json.loads(line)
        u_ = r.get('source_url')
        if u_:
            idx.setdefault(u_, []).append(r)
    return idx


def download(url, path, tries=3):
    last = None
    for a in range(tries):
        part = path.with_suffix(path.suffix + '.part')
        try:
            with requests.get(url, headers={'User-Agent': ARCH}, stream=True, timeout=(30, 180)) as r:
                r.raise_for_status()
                with open(part, 'wb') as f:
                    first = b''; total = 0
                    for ch in r.iter_content(1024 * 512):
                        if ch:
                            if not first: first = ch[:16]
                            f.write(ch); total += len(ch)
                if not first.startswith(b'%PDF-'):
                    part.unlink(missing_ok=True); raise ValueError('not a PDF')
                part.replace(path)
                return total
        except Exception as e:
            last = e; part.unlink(missing_ok=True); time.sleep(4 * (a + 1))
    raise last


def upload(s, path, title, author, publisher, iso, desc):
    dst = EMB / path.name
    if not dst.exists():
        import shutil; shutil.copy2(path, dst)
        embed_pdf_metadata(str(dst), title=title, author=author, publisher=publisher,
                           publication_date=iso, description=desc,
                           keywords='Gerwani; 1965; Indonesia; Langka')
    with open(dst, 'rb') as fh:
        r = s.post(BASE + '/api/webhook/upload', files={'file': (dst.name, fh, 'application/pdf')}, timeout=900)
    m = re.search(r'"book_id"\s*:\s*(\d+)', r.text or '')
    return r.status_code, (m.group(1) if m else None), (r.text or '')[:160]


def main():
    plan = [json.loads(l) for l in open(OUT / 'resolver_plan.jsonl', encoding='utf8')] if (OUT / 'resolver_plan.jsonl').exists() else []
    idx = meta_index()
    s = requests.Session(); s.headers['User-Agent'] = UA
    for k in ('cf_clearance', 'session', 'remember_token'):
        s.cookies.set(k, u.ENV[k], domain='.taratsa.id')
        if k != 'cf_clearance': s.cookies.set(k, u.ENV[k], domain='pustaka.taratsa.id')
    done = {}
    if DL.exists():
        for l in open(DL, encoding='utf8'):
            x = json.loads(l); done[x['source_url']] = x
    n_ok = n_fail = 0
    for i, p in enumerate(plan, 1):
        url = p.get('source_url'); pdf = p.get('pdf_url')
        if not pdf: continue
        rows = idx.get(url, [])
        if not rows: continue
        base = rows[0]
        title = clean(p.get('title') or (base.get('ld') or {}).get('name') or base['id'])
        author = fold(((base.get('ld') or {}).get('author') or {}).get('name') if isinstance((base.get('ld') or {}).get('author'), dict) else ((base.get('ld') or {}).get('author') or ''))
        publisher = fold(clean((base.get('kv') or {}).get('Terbitan') or ''))
        date = ((base.get('ld') or {}).get('datePublished') or '')
        m = re.match(r'(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?', date)
        iso = f"{m.group(1)}-{m.group(2) or '01'}-{m.group(3) or '01'}" if m else ''
        rec = done.get(url) or {'source_url': url, 'pdf_url': pdf, 'langka_ids': [r['id'] for r in rows], 'title': title}
        if rec.get('status') == 'ok':
            continue
        path = FILES / ('res_' + hashlib.sha1(pdf.encode()).hexdigest()[:10] + '.pdf')
        try:
            if not path.exists():
                rec['bytes'] = download(pdf, path)
            rec['pages'] = len(pypdf.PdfReader(str(path), strict=False).pages)
            rec['status'] = 'downloaded'
            up_path = path
            if path.stat().st_size > 95e6:
                comp = FILES / ('comp_' + path.name)
                if not comp.exists():
                    import subprocess
                    subprocess.run(['gs', '-q', '-dNOPAUSE', '-dBATCH', '-dSAFER', '-sDEVICE=pdfwrite',
                                    '-dCompatibilityLevel=1.5', f'-sOutputFile={comp}',
                                    '-dDetectDuplicateImages=true', '-dDownsampleColorImages=true',
                                    '-dColorImageDownsampleType=/Bicubic', '-dColorImageResolution=130',
                                    '-dColorImageDownsampleThreshold=1.0', str(path)], check=True, timeout=1800)
                up_path = comp
                rec['compressed_bytes'] = comp.stat().st_size
                rec['compressed_pages'] = len(pypdf.PdfReader(str(comp), strict=False).pages)
            q = s.get(BASE + '/api/webhook/check', params={'title': title, 'format': 'pdf'}, timeout=90)
            ex = [x for x in q.json().get('results', []) if x.get('exact_match') and
                  (x.get('has_format') is True or 'pdf' in [str(f).lower() for f in (x.get('formats') or [])])] if q.status_code == 200 else []
            if ex:
                rec.update(status='ok', book=ex[0]['book_id'], note='exists'); n_ok += 1
                log(f'exists /book/{ex[0]["book_id"]} {title[:80]}')
            else:
                desc = (f"Sumber digital: {url}\nRekaman katalog Langka: {', '.join(rec['langka_ids'][:6])}\n"
                        f"Digunakan dengan dasar penggunaan wajar (fair use) untuk arsip nirlaba; hak cipta milik penerbit/penulis asli.")
                code, bid, body = upload(s, up_path, title, author, publisher, iso, desc)
                if bid:
                    rd = s.get(f'{BASE}/read/{bid}/pdf', timeout=90, stream=True); rd.close()
                    rec.update(status='ok', book=bid, read=rd.status_code); n_ok += 1
                    log(f'ok /book/{bid} {title[:80]}')
                else:
                    rec.update(status='NOT-SAVED', code=code, body=body); n_fail += 1
                    log(f'NOT-SAVED {code} {title[:70]}')
        except Exception as e:
            rec.update(status='failed', error=f'{type(e).__name__}: {e}'); n_fail += 1
            log(f'FAIL {title[:70]} {e}')
        with open(DL, 'a', encoding='utf8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        allres = {}
        for l in open(DL, encoding='utf8'):
            x = json.loads(l); allres[x['source_url']] = x
        json.dump(list(allres.values()), open(RES, 'w'), ensure_ascii=False, indent=1)
        time.sleep(1.2)
    log(f'done ok={n_ok} fail={n_fail}')


if __name__ == '__main__':
    main()
