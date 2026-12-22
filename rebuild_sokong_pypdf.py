"""Scrub legacy XMP via pikepdf, then rewrite with pypdf so the fork can register
the format, then embed our metadata. Produces the upload copy."""
import json
import os
import sys

import pikepdf
import pypdf

sys.path.insert(0, '/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
from pustaka.pdf import embed_pdf_metadata

ROOT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
OUT = ROOT + '/output/sokong'
D5 = OUT + '/prepared5'
os.makedirs(D5, exist_ok=True)

SLUGS = ['seleksi-koleksi-vol-01-kurniadi-widodo', 'edisi-khusus-reforward-studi-studio',
         'babak-akhir-cinta', 'sokong-edisi-khusus-karantina', 'sokong-edisi-7-landscape']
man = {r['slug']: r for r in json.load(open(OUT + '/manifest.json'))}
rows = []

for slug in SLUGS:
    row = man[slug]
    src = f'{OUT}/drive/{slug}.pdf'
    stage1 = f'{D5}/{slug}.s1.pdf'
    with pikepdf.open(src) as pdf:
        if '/Metadata' in pdf.Root:
            del pdf.Root['/Metadata']
        for page in pdf.pages:
            if '/Metadata' in page:
                del page['/Metadata']
        # blank out every other XMP-bearing stream so no stale variant survives
        for obj in pdf.objects:
            try:
                if isinstance(obj, pikepdf.Stream) and (b'xmpmeta' in obj.read_bytes() or b'<?xpacket' in obj.read_bytes()):
                    obj.write(b'')
            except Exception:
                pass
        pdf.save(stage1)

    stage2 = f'{D5}/{slug}.s2.pdf'
    reader = pypdf.PdfReader(stage1, strict=False)
    writer = pypdf.PdfWriter(clone_from=reader)
    with open(stage2, 'wb') as fh:
        writer.write(fh)

    dst = f'{D5}/{slug}.pdf'
    embed_pdf_metadata(stage2, title=row['title'], author=row['author'], subject=row['description'],
                       keywords='SOKONG!, publikasi digital, zine, Yogyakarta',
                       publisher=row['publisher'], publication_date=row['date'],
                       description=row['description'], write_xmp=True, backup=False)
    os.replace(stage2, dst)

    legacy = 0
    with pikepdf.open(dst) as pdf:
        for obj in pdf.objects:
            try:
                if isinstance(obj, pikepdf.Stream):
                    d = obj.read_bytes()
                    if b'1080 x 1080' in d or b'PENANDA MENUNJU' in d or b'Microsoft Word' in d or b'Dokumen Pindaian' in d:
                        legacy += 1
            except Exception:
                pass
    r = pypdf.PdfReader(dst, strict=False)
    x = r.xmp_metadata
    xtitle = (x.dc_title or {}).get('x-default') if x else None
    n_src = len(pypdf.PdfReader(src, strict=False).pages)
    ok = legacy == 0 and xtitle == row['title'] and len(r.pages) == n_src
    rows.append({'slug': slug, 'title': row['title'], 'author': row['author'],
                 'publisher': row['publisher'], 'date': row['date'], 'file': dst,
                 'source_url': row['source_url'], 'description': row['description'],
                 'pages': len(r.pages), 'legacy': legacy, 'xmp_title': xtitle, 'ok': ok})
    print(f"{slug[:40]:40} pages={len(r.pages)}/{n_src} legacy={legacy} xmp='{str(xtitle)[:36]}' ok={ok}", flush=True)

json.dump(rows, open(OUT + '/manifest_fix5.json', 'w'), ensure_ascii=False, indent=1)
print('built', len(rows), 'all ok', all(r['ok'] for r in rows))
