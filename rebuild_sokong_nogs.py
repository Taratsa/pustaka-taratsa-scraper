"""Build the 5 problem SOKONG files from the originals: strip XMP packets, overwrite
every XMP-bearing stream with our packet, keep the original PDF structure (no gs)."""
import json
import os
import re
import sys

import pikepdf
import pypdf

sys.path.insert(0, '/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
from pustaka.pdf import embed_pdf_metadata

ROOT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
OUT = ROOT + '/output/sokong'
D4 = OUT + '/prepared4'
os.makedirs(D4, exist_ok=True)

SLUGS = ['seleksi-koleksi-vol-01-kurniadi-widodo', 'edisi-khusus-reforward-studi-studio',
         'babak-akhir-cinta', 'sokong-edisi-khusus-karantina', 'sokong-edisi-7-landscape']
man = {r['slug']: r for r in json.load(open(OUT + '/manifest.json'))}
rows = []

for slug in SLUGS:
    row = man[slug]
    src = f'{OUT}/drive/{slug}.pdf'
    stage = f'{D4}/{slug}.stage.pdf'
    # 1. drop the catalog + page XMP references, keep everything else
    with pikepdf.open(src) as pdf:
        if '/Metadata' in pdf.Root:
            del pdf.Root['/Metadata']
        for page in pdf.pages:
            if '/Metadata' in page:
                del page['/Metadata']
        pdf.save(stage)

    # 2. embed ours
    dst = f'{D4}/{slug}.pdf'
    embed_pdf_metadata(stage, title=row['title'], author=row['author'], subject=row['description'],
                       keywords='SOKONG!, publikasi digital, zine, Yogyakarta',
                       publisher=row['publisher'], publication_date=row['date'],
                       description=row['description'], write_xmp=True, backup=False)
    os.replace(stage, dst)

    # 3. neutralise every other XMP-bearing stream
    with pikepdf.open(dst) as pdf:
        root_md = pdf.Root.get('/Metadata')
        ours = bytes(root_md.read_bytes())
        replaced = 0
        for obj in pdf.objects:
            try:
                if isinstance(obj, pikepdf.Stream) and obj.objgen != root_md.objgen:
                    data = obj.read_bytes()
                    if b'xmpmeta' in data or b'<?xpacket' in data:
                        obj.write(ours)
                        replaced += 1
            except Exception:
                pass
        tmp = dst + '.tmp'
        pdf.save(tmp)
    os.replace(tmp, dst)

    # 4. audit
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
    print(f"{slug[:40]:40} pages={len(r.pages)}/{n_src} legacy={legacy} xmp='{str(xtitle)[:38]}' ok={ok}", flush=True)

json.dump(rows, open(OUT + '/manifest_fix4.json', 'w'), ensure_ascii=False, indent=1)
print('built', len(rows), 'all ok', all(r['ok'] for r in rows))
