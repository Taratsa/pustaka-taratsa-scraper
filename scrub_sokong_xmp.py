"""Overwrite every XMP-bearing stream in the prepared SOKONG PDFs with our own packet."""
import json
import re
import sys

import pikepdf
import pypdf

sys.path.insert(0, '/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
from pustaka.pdf import embed_pdf_metadata

ROOT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
OUT = ROOT + '/output/sokong'
D3 = OUT + '/prepared3'

rows = json.load(open(OUT + '/manifest_fix3.json'))
report = []
for row in rows:
    p = row['file']
    with pikepdf.open(p) as pdf:
        root_md = pdf.Root.get('/Metadata')
        ours = bytes(root_md.read_bytes())
        replaced = 0
        for obj in pdf.objects:
            try:
                if not isinstance(obj, pikepdf.Stream):
                    continue
                if obj.objgen == root_md.objgen:
                    continue
                data = obj.read_bytes()
                if b'xmpmeta' in data or b'<?xpacket' in data or b'<rdf:RDF' in data:
                    obj.write(ours)
                    replaced += 1
            except Exception:
                pass
        tmp = p + '.tmp'
        pdf.save(tmp)
    import os
    os.replace(tmp, p)
    embed_pdf_metadata(p, title=row['title'], author=row['author'], subject=row['description'],
                       keywords='SOKONG!, publikasi digital, zine, Yogyakarta',
                       publisher=row['publisher'], publication_date=row['date'],
                       description=row['description'], write_xmp=True, backup=False)
    # audit: every XMP-ish stream must agree on dc:title
    bad = []
    with pikepdf.open(p) as pdf:
        for obj in pdf.objects:
            try:
                if isinstance(obj, pikepdf.Stream) and b'xmpmeta' in obj.read_bytes():
                    txt = obj.read_bytes().decode('utf-8', 'replace')
                    t = re.findall(r'<dc:title>.*?<rdf:li[^>]*>(.*?)</rdf:li>', txt, re.S)
                    if t and t[0].strip() not in (row['title'], row['title'].replace('&', '&amp;')):
                        bad.append(t[0][:50])
            except Exception:
                pass
    r = pypdf.PdfReader(p, strict=False)
    info_ok = (r.metadata or {}).get('/Title') == row['title']
    x = r.xmp_metadata
    xmp_ok = bool(x and (x.dc_title or {}).get('x-default') == row['title'])
    report.append({'slug': row['slug'], 'title': row['title'], 'replaced': replaced,
                   'disagreeing_titles': bad, 'info_ok': info_ok, 'xmp_ok': xmp_ok,
                   'ok': not bad and info_ok and xmp_ok})
    print(f"{row['slug'][:38]:38} replaced={replaced} bad={bad} info={info_ok} xmp={xmp_ok}", flush=True)

json.dump(report, open(OUT + '/xmp_audit.json', 'w'), ensure_ascii=False, indent=1)
print('all ok', all(x['ok'] for x in report))
