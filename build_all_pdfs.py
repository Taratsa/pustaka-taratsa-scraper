#!/usr/bin/env python3
"""Build one searchable PDF per HathiTrust volume from downloaded leaves.

Input : output/logosid_1998/hathitrust/<htid>/leaves/<htid>_pNNNNNN.{png,hocr}
Output: output/logosid_1998/pdf/<htid>.pdf   (300 dpi image layer + invisible OCR text)

Parallel across volumes, biggest first so the long jobs start early. Resumable:
a volume whose PDF already exists with a plausible size is skipped.
"""
import glob
import json
import os
import sys
import time
import traceback
from multiprocessing import Pool
from pathlib import Path

SKILL = '/home/xx/.hermes/skills/hathitrust-browser-download/scripts'
sys.path.insert(0, SKILL)
from build_pdf import build  # noqa: E402

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/logosid_1998')
OUT = ROOT / 'pdf'
LOG = ROOT / 'hathi_build.log'


def log(msg):
    line = f'{time.strftime("%H:%M:%S")} {msg}'
    print(line, flush=True)
    with LOG.open('a') as fh:
        fh.write(line + '\n')


def work(job):
    ident, total, title = job
    out = OUT / f'{ident}.pdf'
    if out.exists() and out.stat().st_size > 50_000:
        return ident, 'skip', out.stat().st_size, 0.0
    src = ROOT / 'hathitrust' / ident / 'leaves'
    pngs = sorted(glob.glob(str(src / f'{ident}_p*.png')))
    if len(pngs) != total:
        return ident, f'leaf-count {len(pngs)}/{total}', 0, 0.0
    t0 = time.time()
    try:
        build(str(src), ident, str(out), title)
    except SystemExit as exc:
        return ident, f'build-refused: {exc}', 0, time.time() - t0
    except Exception as exc:
        return ident, f'ERROR {exc}', 0, time.time() - t0
    return ident, 'built', out.stat().st_size, time.time() - t0


def main():
    probe = json.loads((ROOT / 'hathitrust_probe.json').read_text())
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = [(k, int(v['total']), (v.get('metadata') or {}).get('title') or k)
            for k, v in probe.items()]
    jobs.sort(key=lambda j: -j[1])
    total_pages = sum(j[1] for j in jobs)
    log(f'build start: {len(jobs)} volumes, {total_pages} pages, 3 workers')
    done_pages = ok = failed = 0
    t0 = time.time()
    with Pool(3) as pool:
        for ident, status, size, secs in pool.imap_unordered(work, jobs):
            pages = next(j[1] for j in jobs if j[0] == ident)
            done_pages += pages
            if status in ('built', 'skip'):
                ok += 1
            else:
                failed += 1
            log(f'{ident} {status} pages={pages} bytes={size} {secs:.0f}s '
                f'[{done_pages}/{total_pages} pages, ok={ok} failed={failed}]')
    log(f'build done ok={ok} failed={failed} in {(time.time() - t0) / 60:.1f} min')


if __name__ == '__main__':
    main()
