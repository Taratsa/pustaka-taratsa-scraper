import html
import json
import os
import re
import shutil
import time

import pypdf

from pustaka.pdf import embed_pdf_metadata

ROOT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
OUT = ROOT + '/output/sokong'
DRIVE = OUT + '/drive'
PREP = OUT + '/prepared'
os.makedirs(PREP, exist_ok=True)

PUBLISHER = 'SOKONG!'
AUTHOR = 'SOKONG!'

# Site titles in listing order (en dash preserved).
TITLES = {
    'seleksi-koleksi-vol-01-kurniadi-widodo': 'Seleksi Koleksi Vol. 01: Kurniadi Widodo',
    'volume-1-tanda-mata-pertemanan': 'Tanda Mata Pertemanan, Volume 1',
    'edisi-khusus-reforward-studi-studio': 'Edisi Khusus reForward \u2013 Studi Studio',
    'babak-akhir-cinta': 'Edisi 17 \u2013 Babak Akhir Cinta',
    'sokong-edisi-16-sedekat-dua-ruas-jari': 'Edisi 16 \u2013 Sedekat Dua Ruas Jari',
    'sokong-edisi-khusus-karantina': 'Edisi Khusus \u2013 Karantina',
    'sokong-edisi-15-hikayat-benda': 'Edisi 15 \u2013 Hikayat Benda',
    'sokong-edisi-14-berefleksi': 'Edisi 14 \u2013 Berefleksi',
    'sokong-edisi-13-homemade': 'Edisi 13 \u2013 HOMEMADE',
    'sokong-edisi-12-clr': 'Edisi 12 \u2013 CLR',
    'sokong-edisi-11-abu-abu': 'Edisi 11 \u2013 Abu-Abu',
    'sokong-edisi-10-wakil-wakil': 'Edisi 10 \u2013 Wakil-Wakil',
    'sokong-edisi-9-portrait': 'Edisi 9 \u2013 Portrait',
    'sokong-edisi-8-still-life': 'Edisi 8 \u2013 Still Life',
    'sokong-edisi-7-landscape': 'Edisi 7 \u2013 Landscape',
    'sokong-edisi-6-pertemuan': 'Edisi 6 \u2013 Pertemuan',
    'sokong-edisi-5-kepercayaan': 'Edisi 5 \u2013 Kepercayaan',
    'sokong-edisi-4-pertukaran': 'Edisi 4 \u2013 Pertukaran',
    'sokong-edisi-3-seketika-estetika': 'Edisi 3 \u2013 Seketika Estetika',
    'sokong-2-pasang': 'Edisi 2 \u2013 Pasang',
}


def page_blurb(slug: str) -> str:
    raw = open(f'{OUT}/detail/{slug}.html', encoding='utf-8', errors='replace').read()
    raw = re.sub(r'<(script|style|nav|header|footer)[^>]*>.*?</\1>', ' ', raw, flags=re.S | re.I)
    text = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', raw))).strip()
    start = text.find('Edisi') if 'Edisi' in text[:400] else -1
    lead = text[start:] if start >= 0 else text
    lead = re.sub(r'^(Edisi[^:]{0,40}:)?\s*', '', lead, count=1)
    for marker in ('Download', 'TUTUP DETAIL', 'Memuat data buku'):
        idx = lead.find(marker)
        if idx > 200:
            lead = lead[:idx]
    return lead.strip()[:420]


def main() -> int:
    prog = json.load(open(f'{OUT}/drive_progress.json'))
    manifest = []
    for slug, info in prog.items():
        if info['status'] != 'ok':
            continue
        src = info['file']
        title = TITLES.get(slug) or slug
        reader = pypdf.PdfReader(src, strict=False)
        created = (reader.metadata or {}).get('/CreationDate', '')
        m = re.search(r'D:(\d{4})', str(created))
        year = m.group(1) if m else ''
        date = f'{year}-01-01' if year else ''
        blurb = page_blurb(slug)
        page_url = f'https://sokongpublish.com/publikasi-digital/{slug}/'
        desc = (blurb + ' ' if blurb else '')
        desc += f'Sumber: {page_url}. Diterbitkan oleh {PUBLISHER}.'
        if year:
            desc += f' Tanggal terbit diambil dari metadata berkas PDF ({year}); laman sumber tidak mencantumkan tanggal.'
        dst = f'{PREP}/{slug}.pdf'
        shutil.copy2(src, dst)
        embed_pdf_metadata(
            dst,
            title=title,
            author=AUTHOR,
            subject=desc,
            keywords='SOKONG!, publikasi digital, zine, Yogyakarta',
            publisher=PUBLISHER,
            publication_date=date,
            description=desc,
            write_xmp=True,
            backup=False,
        )
        chk = pypdf.PdfReader(dst, strict=False)
        md = chk.metadata or {}
        ok = (md.get('/Title') == title and md.get('/Author') == AUTHOR
              and md.get('/Publisher') == PUBLISHER)
        manifest.append({
            'slug': slug, 'title': title, 'author': AUTHOR, 'publisher': PUBLISHER,
            'date': date, 'date_basis': 'pdf_creationdate' if year else 'none',
            'pages': len(chk.pages), 'bytes': os.path.getsize(dst),
            'source_url': page_url, 'description': desc, 'file': dst,
            'embed_ok': ok, 'readback': {k: str(v)[:60] for k, v in md.items()},
        })
        print(f"{slug[:40]:40} {len(chk.pages):3}p {date or '-':10} embed_ok={ok} title_ok={md.get('/Title') == title}", flush=True)
    json.dump(manifest, open(f'{OUT}/manifest.json', 'w'), ensure_ascii=False, indent=1)
    print('prepared', len(manifest), '| embed failures', [r['slug'] for r in manifest if not r['embed_ok']])
    print('with date', sum(1 for r in manifest if r['date']), '| without', sum(1 for r in manifest if not r['date']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
