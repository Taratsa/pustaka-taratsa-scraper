#!/usr/bin/env python3
"""Produce an upload copy of every HathiTrust PDF, under the 30 MB transport rule.

Files already <= LIMIT are copied unchanged. Larger ones go through the
ghostscript resolution ladder (150 -> 60 dpi) and the first rung that is under
the limit, smaller than its input, and keeps the page count is kept. The original
in output/logosid_1998/pdf/ is never modified; the copy lands in
output/logosid_1998/upload/<htid>.pdf and is the file that gets metadata + upload.

Usage: compress_hathi.py [--limit-mb 30] [--workers 3] [--only htid,...]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from multiprocessing import Pool
from pathlib import Path

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/logosid_1998')
SRC = ROOT / 'pdf'
DST = ROOT / 'upload'
LOG = ROOT / 'hathi_compress.log'
LADDER = [150, 130, 110, 100, 90, 80, 72, 60, 50]
SKIP = {'coo.31924020739979', 'coo.31924007718731'}   # already in Pustaka with a PDF


def log(msg):
    line = f'{time.strftime("%H:%M:%S")} {msg}'
    print(line, flush=True)
    with LOG.open('a') as fh:
        fh.write(line + '\n')


def pages(path):
    out = subprocess.run(['pdfinfo', str(path)], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if line.startswith('Pages:'):
            return int(line.split(':')[1])
    return 0


def gs(src, dst, dpi):
    cmd = ['gs', '-q', '-dNOPAUSE', '-dBATCH', '-dSAFER', '-sDEVICE=pdfwrite',
           '-dCompatibilityLevel=1.5', f'-sOutputFile={dst}',
           '-dDetectDuplicateImages=true',
           '-dDownsampleColorImages=true', '-dColorImageDownsampleType=/Bicubic',
           f'-dColorImageResolution={dpi}', '-dColorImageDownsampleThreshold=1.0',
           '-dDownsampleGrayImages=true', '-dGrayImageDownsampleType=/Bicubic',
           f'-dGrayImageResolution={dpi}', '-dGrayImageDownsampleThreshold=1.0',
           '-dDownsampleMonoImages=true', '-dMonoImageResolution=300',
           '-dAutoFilterColorImages=false', '-dColorImageFilter=/DCTEncode',
           '-dAutoFilterGrayImages=false', '-dGrayImageFilter=/DCTEncode',
           str(src)]
    subprocess.run(cmd, check=True, capture_output=True)


def work(job):
    htid, limit = job
    src = SRC / f'{htid}.pdf'
    dst = DST / f'{htid}.pdf'
    if dst.exists() and dst.stat().st_size > 10_000:
        return htid, 'skip', dst.stat().st_size, 0, 0.0
    if not src.exists():
        return htid, 'missing-source', 0, 0, 0.0
    before = src.stat().st_size
    want_pages = pages(src)
    if before <= limit:
        shutil.copy2(src, dst)
        return htid, 'copy', before, 0, 0.0
    t0 = time.time()
    for dpi in LADDER:
        tmp = DST / f'{htid}.{dpi}.part.pdf'
        try:
            gs(src, tmp, dpi)
        except subprocess.CalledProcessError as exc:
            return htid, f'gs-failed-{dpi}', before, dpi, time.time() - t0
        size = tmp.stat().st_size
        if size >= before:
            tmp.unlink(missing_ok=True)
            continue
        if pages(tmp) != want_pages:
            tmp.unlink(missing_ok=True)
            continue
        if size <= limit or dpi == LADDER[-1]:
            os.replace(tmp, dst)
            status = 'compressed' if size <= limit else 'over-limit'
            return htid, status, size, dpi, time.time() - t0
        tmp.unlink(missing_ok=True)
    return htid, 'no-candidate', before, 0, time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit-mb', type=float, default=30)
    ap.add_argument('--workers', type=int, default=3)
    ap.add_argument('--only', default='')
    args = ap.parse_args()
    limit = int(args.limit_mb * 1024 * 1024)
    DST.mkdir(parents=True, exist_ok=True)

    ids = [p.stem for p in sorted(SRC.glob('*.pdf')) if p.stem not in SKIP]
    if args.only:
        keep = {x.strip() for x in args.only.split(',')}
        ids = [i for i in ids if i in keep]
    jobs = [(i, limit) for i in ids]
    log(f'compress start: {len(jobs)} volumes, limit {args.limit_mb} MB, {args.workers} workers')
    done = 0
    with Pool(args.workers) as pool:
        for htid, status, size, dpi, secs in pool.imap_unordered(work, jobs):
            done += 1
            log(f'{htid} {status} {size / 1e6:.1f} MB dpi={dpi or "-"} {secs:.0f}s [{done}/{len(jobs)}]')
    log('compress done')


if __name__ == '__main__':
    main()
