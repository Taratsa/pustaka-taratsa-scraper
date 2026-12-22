import json
import os
import subprocess
import sys

import pikepdf
import pypdf

sys.path.insert(0, '/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
from pustaka.pdf import embed_pdf_metadata

ROOT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
OUT = ROOT + '/output/sokong'
D3 = OUT + '/prepared3'
os.makedirs(D3, exist_ok=True)

SLUGS = [
    'seleksi-koleksi-vol-01-kurniadi-widodo',
    'edisi-khusus-reforward-studi-studio',
    'babak-akhir-cinta',
    'sokong-edisi-khusus-karantina',
    'sokong-edisi-7-landscape',
]
man = {r['slug']: r for r in json.load(open(OUT + '/manifest.json'))}
rows = []

for slug in SLUGS:
    row = man[slug]
    src = f'{OUT}/drive/{slug}.pdf'
    gs_out = f'{D3}/{slug}.gs.pdf'
    subprocess.run(
        ['gs', '-q', '-o', gs_out, '-sDEVICE=pdfwrite', '-dPDFSETTINGS=/prepress',
         '-dCompatibilityLevel=1.7', src],
        check=True,
    )
    # strip any XMP that survived, then embed ours
    strip = f'{D3}/{slug}.strip.pdf'
    with pikepdf.open(gs_out) as pdf:
        if '/Metadata' in pdf.Root:
            del pdf.Root['/Metadata']
        for page in pdf.pages:
            if '/Metadata' in page:
                del page['/Metadata']
        pdf.save(strip)
    dst = f'{D3}/{slug}.pdf'
    embed_pdf_metadata(
        strip, title=row['title'], author=row['author'], subject=row['description'],
        keywords='SOKONG!, publikasi digital, zine, Yogyakarta',
        publisher=row['publisher'], publication_date=row['date'],
        description=row['description'], write_xmp=True, backup=False,
    )
    os.replace(strip, dst)

    # verify: no legacy strings in any stream, correct XMP, same page count
    legacy = 0
    with pikepdf.open(dst) as pdf:
        for obj in pdf.objects:
            try:
                if isinstance(obj, pikepdf.Stream):
                    data = obj.read_bytes()
                    if b'1080 x 1080' in data or b'PENANDA MENUNJU SENJA' in data or b'Aprillio' in data:
                        legacy += 1
            except Exception:
                pass
    reader = pypdf.PdfReader(dst, strict=False)
    xmp = reader.xmp_metadata
    xtitle = (xmp.dc_title or {}).get('x-default', '') if xmp else ''
    xcreator = list(xmp.dc_creator) if xmp else []
    pages_src = len(pypdf.PdfReader(src, strict=False).pages)
    ok = (legacy == 0 and xtitle == row['title'] and 'SOKONG!' in ' '.join(xcreator)
          and len(reader.pages) == pages_src)
    rows.append({'slug': slug, 'title': row['title'], 'author': row['author'],
                 'publisher': row['publisher'], 'date': row['date'], 'file': dst,
                 'source_url': row['source_url'], 'description': row['description'],
                 'pages': len(reader.pages), 'legacy_streams': legacy,
                 'xmp_title': xtitle, 'ok': ok})
    print(f"{slug[:40]:40} pages={len(reader.pages)}/{pages_src} legacy={legacy} xmp='{xtitle[:40]}' ok={ok}", flush=True)

json.dump(rows, open(OUT + '/manifest_fix3.json', 'w'), ensure_ascii=False, indent=1)
print('built', len(rows), '| all ok', all(r['ok'] for r in rows))
