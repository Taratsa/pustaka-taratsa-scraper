import json
import os
import shutil
import time

import pikepdf
import pypdf

from pustaka.pdf import embed_pdf_metadata

ROOT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
OUT = ROOT + '/output/sokong'
FIX = OUT + '/prepared2'
os.makedirs(FIX, exist_ok=True)

MISSING = [
    'seleksi-koleksi-vol-01-kurniadi-widodo',
    'edisi-khusus-reforward-studi-studio',
    'babak-akhir-cinta',
    'sokong-edisi-khusus-karantina',
    'sokong-edisi-7-landscape',
]

man = {r['slug']: r for r in json.load(open(OUT + '/manifest.json'))}
rows = []

for slug in MISSING:
    row = man[slug]
    src = OUT + '/drive/' + slug + '.pdf'
    tmp = FIX + '/' + slug + '.strip.pdf'
    # Remove every XMP packet (Root + any page) so our packet is the only one left.
    with pikepdf.open(src) as pdf:
        removed = 0
        if '/Metadata' in pdf.Root:
            del pdf.Root['/Metadata']
            removed += 1
        for page in pdf.pages:
            if '/Metadata' in page:
                del page['/Metadata']
                removed += 1
        pdf.save(tmp)
    dst = FIX + '/' + slug + '.pdf'
    shutil.copy2(tmp, dst)
    embed_pdf_metadata(
        dst,
        title=row['title'], author=row['author'], subject=row['description'],
        keywords='SOKONG!, publikasi digital, zine, Yogyakarta',
        publisher=row['publisher'], publication_date=row['date'],
        description=row['description'], write_xmp=True, backup=False,
    )
    chk = pypdf.PdfReader(dst, strict=False)
    md = chk.metadata or {}
    # confirm exactly one XMP packet and that it says what we want
    with pikepdf.open(dst) as p2:
        metas = ('/Metadata' in p2.Root) + sum(1 for pg in p2.pages if '/Metadata' in pg)
        raw = bytes(p2.Root['/Metadata'].read_bytes()).decode('utf-8', 'replace') if '/Metadata' in p2.Root else ''
    import re as _re
    xmp_title = _re.findall(r'<dc:title>.*?<rdf:li[^>]*>(.*?)</rdf:li>', raw, _re.S)[:1]
    ok = (md.get('/Title') == row['title'] and md.get('/Author') == row['author']
          and md.get('/Publisher') == row['publisher'] and metas == 1 and xmp_title and xmp_title[0].strip() == row['title'])
    rows.append({'slug': slug, 'title': row['title'], 'author': row['author'],
                 'publisher': row['publisher'], 'date': row['date'], 'file': dst,
                 'source_url': row['source_url'], 'description': row['description'],
                 'xmp_packets': metas, 'xmp_title': xmp_title, 'ok': ok,
                 'pages': len(chk.pages)})
    print(f"{slug[:40]:40} packets={metas} xmp={xmp_title} info_title_ok={md.get('/Title') == row['title']} ok={ok}", flush=True)

json.dump(rows, open(OUT + '/manifest_fix.json', 'w'), ensure_ascii=False, indent=1)
print('rebuilt', len(rows), '| all ok', all(r['ok'] for r in rows))
