#!/usr/bin/env python3
"""Prepare LPEM FEB UI 'Economic Outlook' Indonesian-edition PDFs: titles, metadata, strip stray XMP, embed."""
from __future__ import annotations
import hashlib, html, json, logging, re, shutil, sys, unicodedata
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
logging.disable(logging.CRITICAL)
from pdf_metadata_embed import embed_pdf_metadata
from strip_stray_xmp import strip_all_xmp
from pypdf import PdfReader

OUT = Path('output/lpem_economic_outlook'); PREP = OUT / 'prepared'; PREP.mkdir(exist_ok=True)
posts = {r['id']: r for r in json.load(open(OUT / 'posts.json'))}
led = json.load(open(OUT / 'download_ledger_id.json'))
researchers = json.load(open(OUT / 'researchers_raw.json'))

PUBLISHER = 'LPEM FEB UI'
PUBLISHER_FULL = 'Lembaga Penyelidikan Ekonomi dan Masyarakat, Fakultas Ekonomi dan Bisnis, Universitas Indonesia'
AUTHOR = 'LPEM FEB UI'
RIGHTS = ('Hak cipta pada Lembaga Penyelidikan Ekonomi dan Masyarakat FEB UI (LPEM FEB UI); '
          'situs sumber menyatakan "Copyright All Right Reserved". Diarsipkan dengan dasar penggunaan wajar (fair use) '
          'untuk arsip nirlaba.')

# Indonesian-side titles. Source post titles concatenate ID+EN; these follow the Indonesian PDF's own cover / post.
TITLE = {
 22255: 'Indonesia Quarterly Economic Review Q3-2026: Pertumbuhan yang Lebih Tinggi, Bukan Perekonomian yang Lebih Kuat',
 21977: 'Indonesia Economic Outlook 2027: Ketika Pertumbuhan Tak Lagi Terasa Seperti Pertumbuhan',
 21591: 'Indonesia Quarterly Economic Review Q2-2026: Program Pemerintah Menutupi Pertumbuhan yang Lesu',
 21380: 'Indonesia Economic Outlook Q3-2026: Saat Ketidakpastian Menjadi Satu-satunya Kepastian',
 21072: 'Indonesia Economic Outlook Q2-2026: Pertumbuhan Menyamarkan Ekonomi yang Lemah',
 20817: 'Indonesia Economic Outlook Q1-2026: “Kerentanan dari Dalam”',
 20614: 'Indonesia Economic Outlook 2026: Kualitas Pertumbuhan 5% yang Suboptimal',
 20341: 'Indonesia Economic Outlook Q3-2025: “Kondisi Normal Baru di Bawah 5”',
 19272: 'Indonesia Economic Outlook Q2-2025: “Memasuki Pertumbuhan di Bawah 5”',
 18773: 'Indonesia Economic Outlook Q1 2025: Mengejar 8, Kesulitan di 5',
 18411: 'Indonesia Economic Outlook 2025: Stagnasi Sekuler',
 18118: 'Indonesia Economic Outlook Q3 2024: Rentannya Mesin Pertumbuhan Ekonomi',
 17086: 'Ilusi Pertumbuhan yang Stabil: Indonesia Economic Outlook Q2-2024',
 12158: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook 2024',
 11934: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook Triwulan-3 2023',
 11456: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook Triwulan-2 2023',
 11087: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook Triwulan-I 2023',
 10855: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook 2023',
 10487: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook Triwulan-III 2022',
 10272: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook Triwulan-II 2022',
 10041: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook Q1 2022',
 9308: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook 2022',
 9149: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook, Triwulan III-2021',
 9013: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook, Triwulan II-2021',
 8719: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook, Triwulan-I 2021',
 8626: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook 2021',
 8494: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook, Triwulan-III 2020',
 8305: 'Macroeconomic Analysis Series: Indonesia Economic Outlook, Triwulan II-2020',
 8203: 'Seri Analisis Makroekonomi: Quarterly Economic Outlook, Triwulan I-2020',
 8084: 'Macroeconomic Analysis Series: Indonesia Economic Outlook 2020',
 7932: 'Seri Analisis Makroekonomi: Quarterly Economic Outlook Triwulan III-2019',
 7855: 'Seri Analisis Makroekonomi: Quarterly Economic Outlook, Triwulan II-2019',
 7772: 'Seri Analisis Makroekonomi: Quarterly Economic Outlook, Triwulan I-2019',
 7654: 'Seri Analisis Makroekonomi: Quarterly Economic Outlook 2019',
 7428: 'Seri Analisis Makroekonomi: Quarterly Economic Outlook Triwulan-III 2018',
 7179: 'Seri Analisis Makroekonomi: Quarterly Economic Outlook, Triwulan-II 2018',
 6862: 'Seri Analisis Makroekonomi: Quarterly Economic Outlook, Triwulan-I 2018',
 6749: 'Seri Analisis Makroekonomi: Indonesia Economic Outlook 2018',
 6649: 'Analisis Makroekonomi: Laporan Triwulan Perekonomian 2017 Q2: Pertumbuhan PDB Stabil dengan Basis yang Lebih Luas',
 6561: 'LPEM Laporan Triwulan Perekonomian 2017 Q1',
 5777: 'LPEM Laporan Triwulanan Perekonomian 2016 Q4',
 5147: 'LPEM Laporan Triwulan Perekonomian 2016 Q3',
 5028: 'LPEM Laporan Triwulan Perekonomian 2016 Q2',
 15570: 'Seri Analisis Makroekonomi: Inflasi Bulanan Februari 2024',
}
ID_W = set('dan yang di untuk dengan pada dalam ini tahun pertumbuhan ekonomi tidak akan dari sebesar triwulan'.split())
EN_W = set('the and of to in for with growth economic that is are was this year quarter from by'.split())


def fold(s: str) -> str:
    s = (s or '').replace('\u2013', '-').replace('\u2014', '-').replace('\u2018', "'").replace('\u2019', "'")
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().strip()


def id_abstract(pid: int) -> str:
    body = posts[pid]['body']
    paras = [re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', p))).strip()
             for p in re.findall(r'<(?:p|li)\b[^>]*>(.*?)</(?:p|li)>', body, flags=re.S)]
    best, bs = '', 0
    for p in paras:
        if len(p) < 120: continue
        w = re.findall(r'[a-z]+', p.lower()); i = sum(x in ID_W for x in w); e = sum(x in EN_W for x in w)
        if i > e * 1.3 and i > bs: best, bs = p, i
    if not best:
        return ''
    return best if len(best) <= 1100 else best[:1097].rsplit(' ', 1)[0] + '...'


def clean_names(ns):
    out = []
    for n in ns:
        n = re.sub(r'^(?:Group|Researchers)\s+', '', n)
        n = re.sub(r'\s*\((?:Director|Head of Research|Kepala Kajian ?)\)', '', n).strip()
        if n and n not in out: out.append(n)
    return out


rows = []
for l in led:
    pid = int(l['post']); p = posts[pid]
    src = Path(l.get('compressed_path') or l['file'])
    title = TITLE[pid]
    date = p['date'][:10]
    names = clean_names(researchers.get(str(pid), []))
    abstract = id_abstract(pid)
    desc = []
    if abstract: desc.append(abstract)
    desc.append(f'Laporan seri Economic Outlook, {PUBLISHER_FULL}. Edisi bahasa Indonesia.')
    if names:
        desc.append('Peneliti yang tercantum pada sampul/halaman awal: ' + '; '.join(names) + '.')
    desc.append('Sumber: ' + p['link'] + ' (berkas: ' + l['url'] + ').')
    desc.append(RIGHTS)
    description = ' '.join(desc)
    subject = 'Ekonomi Indonesia; Makroekonomi; Prospek ekonomi; Economic Outlook; LPEM FEB UI'
    dst = PREP / f'lpem-eo-{pid}-id.pdf'
    shutil.copy2(src, dst)
    packets_before = dst.read_bytes().count(b'<?xpacket begin')
    tmp = dst.with_suffix('.stripped.pdf'); strip_all_xmp(dst, tmp); shutil.move(str(tmp), dst)
    embed_pdf_metadata(str(dst), title=title, author=AUTHOR, subject=subject, keywords=subject, publisher=PUBLISHER,
                       publication_date=date, description=description)
    rd = PdfReader(str(dst)); md = rd.metadata or {}
    raw = dst.read_bytes()
    assert raw.count(b'<?xpacket begin') == 1, (pid, raw.count(b'<?xpacket begin'))
    assert str(md.get('/Title')) == title and str(md.get('/Author')) == AUTHOR and str(md.get('/Publisher')) == PUBLISHER, (pid, md)
    assert len(rd.pages) == l['pages'], (pid, len(rd.pages), l['pages'])
    x = rd.xmp_metadata; assert x is not None and list(x.dc_creator or []) == [AUTHOR], (pid, x and x.dc_creator)
    rows.append({'post': pid, 'title': title, 'author': AUTHOR, 'publisher': PUBLISHER, 'date': date, 'pages': len(rd.pages),
                 'path': str(dst), 'bytes': dst.stat().st_size, 'sha256': hashlib.sha256(raw).hexdigest(),
                 'source_url': p['link'], 'file_url': l['url'], 'source_sha256': l['sha256'], 'source_bytes': l['bytes'],
                 'compressed': bool(l.get('compressed_path')), 'xmp_packets_before': packets_before,
                 'abstract_lang_id': bool(abstract), 'researchers': names})
    print(f"{pid} {date} {len(rd.pages):>3}pp {dst.stat().st_size/1e6:5.2f}MB xmp {packets_before}->1 abstract={'id' if abstract else 'NONE'} | {title[:70]}", flush=True)
low = [r['title'].casefold() for r in rows]; assert len(set(low)) == len(low), 'duplicate titles'
json.dump(rows, open(OUT / 'prepare_manifest.json', 'w'), ensure_ascii=False, indent=1)
print('prepared', len(rows), '| without Indonesian abstract:', [r['post'] for r in rows if not r['abstract_lang_id']])
