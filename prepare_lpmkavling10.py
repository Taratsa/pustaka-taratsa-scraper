#!/usr/bin/env python3
"""Embed source-backed metadata into the four LPM Kavling 10 PDFs."""
from __future__ import annotations
import hashlib, json, re, shutil, unicodedata
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pdf_metadata_embed import embed_pdf_metadata
from strip_stray_xmp import strip_all_xmp
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'output/lpmkavling10'
SRC = Path('/home/xx/.hermes/cache/scratch/lpm-downloads')
PREP = OUT / 'prepared'; PREP.mkdir(parents=True, exist_ok=True)

POST = 'https://lpmkavling10.com/2026/12/majalah-kavling10-edisi-2026-akar-temaram-kanjuruhan/'
POST_J = 'https://lpmkavling10.com/2018/08/unduh-jurnal-pkk-maba-2018/'
RIGHTS = ('Dasar pengarsipan: penggunaan wajar (fair use) untuk arsip nirlaba; '
          'sumber tidak menyatakan lisensi. Hak cipta tetap pada Redaksi Kavling10/UAPKM Universitas Brawijaya.')

ROWS = [
    {
        'file': 'Majalah Kavling10 2026.pdf',
        'title': 'Majalah Kavling10 Edisi 2026: Akar Temaram Kanjuruhan',
        'author': 'Redaksi Kavling10',
        'publisher': 'UAPKM Kavling10',
        'date': '2026-12-12',
        'subject': 'Pers mahasiswa; Universitas Brawijaya; Tragedi Kanjuruhan; Jurnalisme kampus',
        'description': (
            'Majalah tahunan Redaksi Kavling10 (Unit Aktivitas Pers Kampus Mahasiswa, Universitas Brawijaya), '
            'Edisi 2026 bertema "Akar Temaram Kanjuruhan": reportase dan diskusi mengenai Tragedi Kanjuruhan '
            '1 Oktober 2022 serta kaburnya pertanggungjawaban negara. '
            'Susunan Redaksi tercantum di halaman 10: Badra D. Ahmad (Penanggung Jawab/Pemimpin Redaksi), '
            'Tajul Asrori (Redaktur Pelaksana), Fenita Salsabila (Redaktur/Reporter). '
            'Diposkan 12 Desember 2026. Sumber: ' + POST + '. ' + RIGHTS),
        'source_url': POST,
        'post_date': '2026-12-12',
    },
    {
        'file': 'JUROS UAPKM UB 2018 #1.pdf',
        'title': 'Jurnal PKK Mahasiswa Baru UB (JUROS) 2018: Edisi 1',
        'author': 'Redaksi Kavling10',
        'publisher': 'UAPKM Kavling10',
        'date': '2018-08-14',
        'subject': 'Pers mahasiswa; Universitas Brawijaya; Ospek; Jurnalisme kampus',
        'description': (
            'JUROS (Jurnal Ospek) atau Jurnal PKK MABA, terbitan tahunan Kavling10 untuk mengawal '
            'PKK MABA Universitas Brawijaya. Edisi 1, Selasa 14 Agustus 2018; liputan radikalisme di kampus '
            'dan pernyataan BNPT soal tujuh PTN. Sumber: ' + POST_J + '. ' + RIGHTS),
        'source_url': POST_J,
        'post_date': '2018-08-21',
    },
    {
        'file': 'JUROS UAPKM UB 2018 #2.pdf',
        'title': 'Jurnal PKK Mahasiswa Baru UB (JUROS) 2018: Edisi 2',
        'author': 'Redaksi Kavling10',
        'publisher': 'UAPKM Kavling10',
        'date': '2018-08-15',
        'subject': 'Pers mahasiswa; Universitas Brawijaya; Ospek; Jurnalisme kampus',
        'description': (
            'JUROS (Jurnal Ospek) atau Jurnal PKK MABA, terbitan tahunan Kavling10. Edisi 2, Rabu 15 Agustus 2018; '
            'liputan potensi konflik antarumat beragama dan aksi teror Surabaya Mei 2018. Sumber: ' + POST_J + '. ' + RIGHTS),
        'source_url': POST_J,
        'post_date': '2018-08-21',
    },
    {
        'file': 'JUROS UAPKM UB 2018 #3.pdf',
        'title': 'Jurnal PKK Mahasiswa Baru UB (JUROS) 2018: Edisi 3',
        'author': 'Redaksi Kavling10',
        'publisher': 'UAPKM Kavling10',
        'date': '2018-08-16',
        'subject': 'Pers mahasiswa; Universitas Brawijaya; Ospek; Jurnalisme kampus',
        'description': (
            'JUROS (Jurnal Ospek) atau Jurnal PKK MABA, terbitan tahunan Kavling10. Edisi 3, Kamis 16 Agustus 2018; '
            'liputan kerentanan mahasiswa eksakta terhadap narasi radikalisme. Sumber: ' + POST_J + '. ' + RIGHTS),
        'source_url': POST_J,
        'post_date': '2018-08-21',
    },
]


def fold(s: str) -> str:
    s = (s or '').replace('\u2013', '-').replace('\u2014', '-').replace('\u2018', "'").replace('\u2019', "'")
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().strip()


def dedupe_tags(value: str) -> str:
    seen, out = set(), []
    for part in (value or '').split(';'):
        p = part.strip()
        if p and p.casefold() not in seen:
            seen.add(p.casefold()); out.append(p)
    return '; '.join(out)


rows = []
for row in ROWS:
    src = SRC / row['file']
    dst = PREP / (src.stem.replace(' ', '-').replace('#', 'no') + '.pdf')
    shutil.copy2(src, dst)
    # InDesign writes one XMP packet per embedded image; Calibre-Web reads the
    # first packet it finds, so an image's dc:creator ("User") would override
    # this document's metadata. Strip every packet, then write exactly one.
    stripped = strip_all_xmp(dst, dst.with_suffix('.stripped.pdf'))
    shutil.move(str(dst.with_suffix('.stripped.pdf')), dst)
    title, author, publisher = fold(row['title']), fold(row['author']), fold(row['publisher'])
    subject = dedupe_tags(row['subject'])
    embed_pdf_metadata(str(dst), title=title, author=author, subject=subject,
                       keywords=subject, publisher=publisher,
                       publication_date=row['date'], description=row['description'])
    a, b = PdfReader(str(src)), PdfReader(str(dst))
    md = b.metadata or {}
    assert len(a.pages) == len(b.pages), (row['file'], len(a.pages), len(b.pages))
    for k, v in (('/Title', title), ('/Author', author), ('/Publisher', publisher), ('/Subject', subject), ('/Keywords', subject)):
        assert str(md.get(k, '')) == v, (row['file'], k, md.get(k), v)
    rec = {**row, 'path': str(dst), 'pages': len(b.pages), 'bytes': dst.stat().st_size,
           'source_bytes': src.stat().st_size,
           'compressed': False,
           'compression_note': 'not compressed: gs pdfwrite inflated 62.7MB->184MB at 150 and 100 dpi; '
                               'images already JPEG at page-appropriate ppi; file is under the ~95MB ceiling',
           'sha256': hashlib.sha256(dst.read_bytes()).hexdigest(),
           'source_sha256': hashlib.sha256(src.read_bytes()).hexdigest()}
    assert rec['bytes'] < 95_000_000
    rows.append(rec)
    print(row['title'], '|', rec['pages'], 'pp |', round(rec['bytes'] / 1e6, 1), 'MB | metadata verified', flush=True)

(OUT / 'prepare_manifest.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1))
print('prepared', len(rows))
