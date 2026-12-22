#!/usr/bin/env python3
"""Embed the manifest metadata into each upload copy and verify the read-back.

Works on output/logosid_1998/upload/<htid>.pdf (the compressed or copied file),
never on the full-fidelity original in pdf/. Writes hathi_embed_report.json.
"""
import argparse
import json
import sys
import traceback
from pathlib import Path

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'output') if False else str(ROOT))

from pustaka.pdf import embed_pdf_metadata  # noqa: E402
from pypdf import PdfReader  # noqa: E402

OUT = ROOT / 'output/logosid_1998'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', default='', help='comma-separated htids')
    args = ap.parse_args()
    only = {x.strip() for x in args.only.split(',') if x.strip()}
    manifest = json.loads((OUT / 'hathi_upload_manifest.json').read_text())
    if only:
        manifest = [m for m in manifest if m['hathi_id'] in only]
    report, problems = [], []
    for m in manifest:
        pdf = OUT / 'upload' / f"{m['hathi_id']}.pdf"
        if not pdf.exists():
            problems.append(f"{m['hathi_id']}: no upload copy yet")
            continue
        row = {'hathi_id': m['hathi_id'], 'file': str(pdf), 'bytes': pdf.stat().st_size}
        try:
            embed_pdf_metadata(
                str(pdf),
                title=m['title'],
                author=m['author'],
                subject=m['subject'],
                keywords=m['keywords'],
                publisher=m['publisher'],
                publication_date=m['publication_date'],
                description=m['description'],
                backup=False,
            )
        except Exception:
            problems.append(f"{m['hathi_id']}: embed failed\n{traceback.format_exc()}")
            continue
        reader = PdfReader(str(pdf))
        info = reader.metadata or {}
        xmp = reader.xmp_metadata
        row.update({
            'pages': len(reader.pages),
            'Title': info.get('/Title'),
            'Author': info.get('/Author'),
            'Publisher': info.get('/Publisher'),
            'Date': info.get('/Date'),
            'xmp': bool(xmp and (xmp.dc_title or xmp.dc_description)),
        })
        expect_pages = m['pages']
        if row['pages'] != expect_pages:
            problems.append(f"{m['hathi_id']}: pages {row['pages']} != {expect_pages}")
        for key, want in (('/Title', m['title']), ('/Publisher', m['publisher']),
                          ('/Author', m['author'])):
            if want and info.get(key) != want:
                problems.append(f"{m['hathi_id']}: {key} read-back {info.get(key)!r} != {want!r}")
        report.append(row)
        print(f"{m['hathi_id']:<22} {row['bytes'] / 1e6:>6.1f} MB {row['pages']:>5}p "
              f"title={'ok' if row['Title'] == m['title'] else 'MISMATCH'} "
              f"publisher={'ok' if (not m['publisher'] or row['Publisher'] == m['publisher']) else 'MISSING'}")

    (OUT / 'hathi_embed_report.json').write_text(
        json.dumps({'embedded': report, 'problems': problems}, ensure_ascii=False, indent=1) + '\n')
    print(f'\nembedded {len(report)} files, {len(problems)} problems')
    for p in problems:
        print('  !', p)


if __name__ == '__main__':
    main()
