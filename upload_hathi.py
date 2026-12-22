#!/usr/bin/env python3
"""Upload the prepared HathiTrust PDFs to Pustaka Taratsa, with checks on both sides.

Per volume: webcheck (title + pdf) -> upload multipart -> webcheck again ->
require exact title match and a PDF format. Results append to
output/logosid_1998/hathi_upload_results.json so an interrupted run resumes.

A single-instance lock prevents a second runner from double-uploading.
"""
import argparse
import fcntl
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

import requests

BASE = 'https://pustaka.taratsa.id'
COOKIE = Path('/home/xx/.hermes/skills/productivity/pustaka-taratsa-upload/cookies.env')
OUT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/logosid_1998')
LOCK = OUT / '.hathi_upload.lock'
RESULTS = OUT / 'hathi_upload_results.json'
# Already in Pustaka under another title; uploading would duplicate them.
ALREADY_IN_CATALOGUE = {
    'coo.31924020739979',   # book 687, has PDF
    'coo.31924007718731',   # books 499 + 1907, has PDF
}
# Use the live record's exact title so the PDF attaches as a second format
# instead of creating a sibling record (1402 is EPUB-only).
# The upload endpoint takes only the file: the title is read from the PDF's embedded
# metadata, so passing a different title here changes nothing (verified 2026-12-04).
TITLE_OVERRIDE = {}


def log(msg):
    line = f'{time.strftime("%H:%M:%S")} {msg}'
    print(line, flush=True)
    with (OUT / 'hathi_upload.log').open('a') as fh:
        fh.write(line + '\n')


def session():
    values = {}
    for line in COOKIE.read_text().splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.split('=', 1)
            values[k.strip()] = v.strip()
    s = requests.Session()
    s.headers['User-Agent'] = 'Hermes-Upload/1.0'
    for k in ('cf_clearance', 'session', 'remember_token'):
        s.cookies.set(k, values[k], domain='.taratsa.id', path='/')
        s.cookies.set(k, values[k], domain='pustaka.taratsa.id', path='/')
    r = s.get(BASE + '/', timeout=30)
    if r.status_code != 200:
        sys.exit(f'Pustaka session check failed: HTTP {r.status_code}')
    return s


def check(s, title):
    q = urllib.parse.urlencode({'title': title, 'format': 'pdf'})
    r = s.get(f'{BASE}/api/webhook/check?{q}', timeout=45)
    r.raise_for_status()
    return r.json()


def has_pdf(res):
    return any(x.get('has_format') for x in res.get('results') or [])


def upload(s, path, title):
    safe = re.sub(r'[^A-Za-z0-9._-]+', '-', path.stem)[:80] + '.pdf'
    with path.open('rb') as fh:
        r = s.post(BASE + '/api/webhook/upload',
                   files={'file': (safe, fh, 'application/pdf')}, timeout=900)
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', default='')
    ap.add_argument('--limit', type=int, default=0)
    args = ap.parse_args()

    lock_fh = LOCK.open('w')
    try:
        fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit('another uploader holds the lock')

    manifest = json.loads((OUT / 'hathi_upload_manifest.json').read_text())
    only = {x.strip() for x in args.only.split(',') if x.strip()}
    if only:
        manifest = [m for m in manifest if m['hathi_id'] in only]

    done = {}
    if RESULTS.exists():
        for row in json.loads(RESULTS.read_text()):
            if row.get('status') in ('uploaded', 'exists'):
                done[row['hathi_id']] = row

    s = session()
    results = list(done.values())
    uploaded = skipped = failed = 0
    for m in manifest:
        htid = m['hathi_id']
        if htid in ALREADY_IN_CATALOGUE:
            log(f'{htid} already in the catalogue under another title, skipping')
            continue
        if htid in done:
            log(f'{htid} already done ({done[htid]["status"]}), skipping')
            continue
        if args.limit and uploaded >= args.limit:
            log('upload limit reached')
            break
        title = TITLE_OVERRIDE.get(htid, m['title'])
        pdf = OUT / 'upload' / f'{htid}.pdf'
        if not pdf.exists():
            log(f'{htid} no upload copy, skipping')
            continue
        before = check(s, title)
        if before.get('exact_match') and has_pdf(before):
            log(f'{htid} already present with PDF (book '
                f'{(before.get("results") or [{}])[0].get("book_id")}), skipping')
            row = {'hathi_id': htid, 'title': m['title'], 'status': 'exists', 'check': before}
            results.append(row)
            done[htid] = row
            RESULTS.write_text(json.dumps(results, ensure_ascii=False, indent=1) + '\n')
            skipped += 1
            continue

        r = upload(s, pdf, title)
        body = {}
        try:
            body = r.json()
        except Exception:
            body = {'text': r.text[:400]}
        log(f'{htid} upload HTTP {r.status_code} {json.dumps(body)[:220]}')

        if r.status_code >= 500:
            # the book may still have been created; check before retrying
            time.sleep(5)
            after = check(s, title)
            if after.get('exact_match') and has_pdf(after):
                row = {'hathi_id': htid, 'title': m['title'], 'status': 'uploaded-after-5xx',
                       'upload': body, 'check': after}
                log(f'{htid} confirmed present after HTTP {r.status_code}')
                results.append(row)
                done[htid] = row
                RESULTS.write_text(json.dumps(results, ensure_ascii=False, indent=1) + '\n')
                uploaded += 1
                continue
            log(f'{htid} FAILED: HTTP {r.status_code}')
            failed += 1
            continue

        echo_bad = []
        if body.get('title') != title:
            echo_bad.append(f"title {body.get('title')!r} != {title!r}")
        if m['author'] and body.get('author') in (None, '', 'Tidak diketahui'):
            echo_bad.append(f"author lost ({body.get('author')!r}, want {m['author']!r})")
        if m['publisher'] and not body.get('publisher'):
            echo_bad.append(f"publisher lost (want {m['publisher']!r})")
        if echo_bad:
            log(f'{htid} ECHO MISMATCH after creating book {body.get("book_id")}: ' + '; '.join(echo_bad))
            results.append({'hathi_id': htid, 'title': m['title'], 'status': 'echo-mismatch',
                            'upload': body, 'problems': echo_bad})
            RESULTS.write_text(json.dumps(results, ensure_ascii=False, indent=1) + '\n')
            log('HALTING: a mismatched record is permanent (no delete path); fix the file before any further upload')
            sys.exit(2)

        time.sleep(2)
        after = check(s, title)
        ok = after.get('exact_match') and has_pdf(after)
        row = {'hathi_id': htid, 'title': m['title'],
               'status': 'uploaded' if ok else 'upload-unconfirmed',
               'bytes': pdf.stat().st_size, 'upload': body, 'check': after}
        results.append(row)
        RESULTS.write_text(json.dumps(results, ensure_ascii=False, indent=1) + '\n')
        if ok:
            book = (after.get('results') or [{}])[0]
            log(f'{htid} OK book {book.get("book_id")} {book.get("url")} '
                f'publishers={book.get("publishers")} languages={book.get("languages")}')
            done[htid] = row
            uploaded += 1
        else:
            log(f'{htid} NOT CONFIRMED: {json.dumps(after)[:300]}')
            failed += 1

    log(f'done: uploaded={uploaded} already={skipped} failed={failed} total={len(results)}')
    print(json.dumps({'uploaded': uploaded, 'already': skipped, 'failed': failed}))


if __name__ == '__main__':
    main()
