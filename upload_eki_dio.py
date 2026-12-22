import json, re, sys, shutil, unicodedata, importlib.util, requests
sys.path.insert(0, '.')
from pustaka.pdf import embed_pdf_metadata
spec = importlib.util.spec_from_file_location('u', '/home/xx/data/apps/marxists-upload/upload_marxists.py')
u = importlib.util.module_from_spec(spec); spec.loader.exec_module(u)
BASE = 'https://pustaka.taratsa.id'
OUT = 'output/langka_gerwani/'
URL = 'https://archive.org/download/eki-dio-1-00000/EKI_DIO_1_00000.pdf'
row = [json.loads(l) for l in open(OUT + 'direct_pdf_downloads.jsonl', encoding='utf8') if URL in l][0]
fold = lambda s: unicodedata.normalize('NFKD', (s or '').replace('\u2019', "'").replace('\u2013', '-')).encode('ascii', 'ignore').decode().strip()
title = re.sub(r'\s+', ' ', row['title']).strip(' .,;:')
a = row.get('author'); author = fold(a.get('name') if isinstance(a, dict) else a)
publisher = fold(row.get('publisher') or '')
m = re.match(r'(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?', row.get('date') or '')
iso = f"{m.group(1)}-{m.group(2) or '01'}-{m.group(3) or '01'}" if m else ''
print('META', json.dumps(dict(title=title, author=author, publisher=publisher, date=iso, ids=row['langka_ids']), ensure_ascii=False))
s = requests.Session(); s.headers['User-Agent'] = 'Hermes-Upload/1.0'
for k in ('cf_clearance', 'session', 'remember_token'):
    s.cookies.set(k, u.ENV[k], domain='.taratsa.id')
    if k != 'cf_clearance': s.cookies.set(k, u.ENV[k], domain='pustaka.taratsa.id')
q = s.get(BASE + '/api/webhook/check', params={'title': title, 'format': 'pdf'}, timeout=90)
print('CHECK', q.status_code, q.text[:300])
ex = [x for x in q.json().get('results', []) if x.get('exact_match') and x.get('has_format')] if q.status_code == 200 else None
if ex is None: raise SystemExit('check failed')
if ex: raise SystemExit(f'exact duplicate exists: {ex[0]}')
src = OUT + 'files/comp96_aadb22e3f5_EKI_DIO_1_00000.pdf'; dst = OUT + 'embedded/comp96_EKI_DIO_1_00000.pdf'
shutil.copy2(src, dst)
desc = (f"Sumber digital: {URL}\nRekaman katalog Langka: {', '.join(row['langka_ids'])}\n"
        "Catatan: berkas ini adalah salinan beresolusi lebih rendah (96 dpi, 31 halaman, 7,7 MB) dari berkas asli 110,4 MB "
        "(SHA-256 asli 14f18cd6ca09ec097ea4451bd73fbfdedbf6c94b2c95fb7f0846073228890ff4) agar dapat diunggah.\n"
        "Digunakan dengan dasar penggunaan wajar (fair use) untuk arsip nirlaba; hak cipta milik penerbit/penulis asli.")
embed_pdf_metadata(dst, title=title, author=author, publisher=publisher, publication_date=iso, description=desc, keywords='Gerwani; 1965; Indonesia; Langka')
with open(dst, 'rb') as fh:
    r = s.post(BASE + '/api/webhook/upload', files={'file': (dst.split('/')[-1], fh, 'application/pdf')}, timeout=900)
m = re.search(r'"book_id"\s*:\s*(\d+)', r.text or '')
print('UPLOAD', r.status_code, m.group(1) if m else r.text[:200])
if m:
    bid = m.group(1)
    rd = s.get(f'{BASE}/read/{bid}/pdf', timeout=90, stream=True); rd.close()
    c = s.get(BASE + '/api/webhook/check', params={'title': title, 'format': 'pdf'}, timeout=90).json()
    print('READ', rd.status_code, 'RECHECK', [(x.get('book_id'), x.get('exact_match'), x.get('has_format')) for x in c.get('results', [])][:3])
