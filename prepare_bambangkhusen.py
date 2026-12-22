#!/usr/bin/env python3
"""Embed source-derived metadata into copies of the Bambang Khusen PDFs."""
from __future__ import annotations
import json, re, shutil, unicodedata
from pathlib import Path
from pypdf import PdfReader
from pdf_metadata_embed import embed_pdf_metadata

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'output/bambangkhusen'; SRC=OUT/'files'; PREP=OUT/'prepared'; PREP.mkdir(exist_ok=True)
MAN=OUT/'manifest.jsonl'; LED=OUT/'prepare_manifest.jsonl'
BASE_DESC='Sumber: https://bambangkhusenalmarie.wordpress.com/unduh/. '
RIGHTS='Hak cipta dan izin reproduksi: arsip ini menggunakan dasar penggunaan wajar (fair use) untuk arsip nirlaba; hak cipta tetap pada pencipta, penerjemah, pengkaji, penerbit, dan kontributor masing-masing. '

def fold(s):
    s=(s or '').replace('–','-').replace('—','-').replace('‘',"'").replace('’',"'").replace('“','"').replace('”','"')
    return unicodedata.normalize('NFKD',s).encode('ascii','ignore').decode().strip()

def year(phrase):
    if not phrase:return ''
    # Use only the source's first-issue/publication date, never the WordPress upload year.
    p=phrase.lower()
    mm={'januari':'01','februari':'02','maret':'03','april':'04','mei':'05','juni':'06','juli':'07','agustus':'08','september':'09','oktober':'10','nopember':'11','november':'11','desember':'12'}
    m=re.search(r'(januari|februari|maret|april|mei|juni|juli|agustus|september|oktober|nopember|november|desember)[^0-9]{0,20}(\d{4})',p)
    if m:return m.group(2)+'-'+mm[m.group(1)]
    # A bare year is used only when the title-page wording makes it a work/publication date.
    m=re.search(r'\b(18|19|20)\d{2}\b',p)
    return m.group(0) if m else ''

def make_desc(row):
    pieces=[row['original_work']]
    if row.get('date_phrase'): pieces.append('Tanggal/keterangan terbit dari halaman sumber: '+row['date_phrase'])
    # Preserve printed attribution/rights wording; do not assert a licence.
    if row.get('rights_text'): pieces.append('Keterangan hak pada PDF: '+'; '.join(row['rights_text']))
    pieces.append('Sumber asli dan metadata: '+row['source_url'])
    pieces.append('Dasar pengarsipan: penggunaan wajar (fair use) untuk arsip nirlaba; bukan pernyataan lisensi dari sumber.')
    return BASE_DESC+' '.join(pieces)

rows=[json.loads(x) for x in MAN.read_text().splitlines() if x.strip()]
# Publisher is recorded only when the source imprint explicitly says it is a publisher. BK Books is a layout/PDF-maker credit, not an imprint.
EXPLICIT_PUBLISHER_FILES={'2023-06_teras-paguneman-full.pdf'}
# The source PDF itself explicitly prohibits redistribution/commercial use without permission.
HOLD={'2025-09_centhini-buku-kawruh-tosan-aji.pdf'}
with LED.open('w',encoding='utf8') as log:
    for row in rows:
        src=Path(row['path']); dst=PREP/src.name
        rec={'file':src.name,'source_path':str(src),'path':str(dst),'source_sha256':row['sha256'],'title':row['title']}
        if src.name in HOLD:
            rec.update(status='held_rights',reason='PDF states: Hak cipta pada penulis; Mohon tidak menyebarkan, mengkomersialkan atau memakai sebagai konten berbayar tanpa izin dari penulis')
            log.write(json.dumps(rec,ensure_ascii=False)+'\n'); continue
        title=fold(row['title']); author=fold(row['author']); publisher='BK Books' if src.name in EXPLICIT_PUBLISHER_FILES else ''
        pubdate=year(row.get('date_phrase',''))
        subject='; '.join(dict.fromkeys([row['original_work'].split(';')[0], 'Kajian Sastra Klasik', 'Bahasa Jawa' if row['language']=='jav' else 'Bahasa Indonesia']))
        keywords='; '.join(dict.fromkeys([x.strip() for x in subject.split(';') if x.strip()]))
        desc=make_desc(row)
        shutil.copy2(src,dst)
        embed_pdf_metadata(str(dst),title=title,author=author,subject=subject,keywords=keywords,publisher=publisher,publication_date=pubdate,description=desc,backup=False)
        rd=PdfReader(str(dst),strict=False); md=rd.metadata or {}
        # pypdf's reader is the upload-facing verification layer.
        checks={'/Title':title,'/Author':author,'/Subject':subject,'/Keywords':keywords}
        ok=all(str(md.get(k,''))==v for k,v in checks.items()) and (not publisher or str(md.get('/Publisher',''))==publisher) and len(rd.pages)==len(PdfReader(str(src),strict=False).pages)
        if not ok: raise RuntimeError(f'metadata/page verification failed {src.name}: {md}')
        rec.update(status='prepared',title=title,author=author,publisher=publisher,language=row['language'],publication_date=pubdate,subject=subject,keywords=keywords,description=desc,bytes=dst.stat().st_size,prepared_sha256=__import__('hashlib').sha256(dst.read_bytes()).hexdigest(),pages=len(rd.pages),metadata_verified=True)
        log.write(json.dumps(rec,ensure_ascii=False)+'\n'); log.flush()
print('prepared',sum(1 for x in LED.read_text().splitlines() if '"status": "prepared"' in x),'held',sum(1 for x in LED.read_text().splitlines() if 'held_rights' in x))
