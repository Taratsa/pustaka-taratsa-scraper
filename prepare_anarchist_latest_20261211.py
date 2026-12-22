#!/usr/bin/env python3
"""Prepare the current ten newest id.anarchistlibraries.net EPUBs."""
from __future__ import annotations
import html, json, re, shutil, time, zipfile
from pathlib import Path
from pustaka.epub import embed_epub_metadata

ROOT=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT=ROOT/'output/anarchist_latest_20261211'; PREP=OUT/'prepared'; PREP.mkdir(exist_ok=True)
BASIS='Digunakan dengan dasar penggunaan wajar (fair use) untuk arsip nirlaba; hak cipta milik penulis/penerbit asli.'
rows=json.load(open(OUT/'details.json'))

def date(s):
 m=re.search(r'(19|20)\d{2}',s or '')
 return f'{m.group(0)}-01-01' if m else ''
def dedupe(vals):
 out=[]
 for v in vals:
  v=v.strip()
  if v and v.casefold() not in [x.casefold() for x in out]: out.append(v)
 return out
out=[]
for r in rows:
 if r.get('taratsa_exact_epub'): continue
 src=Path(r['raw_path']); dst=PREP/src.name; shutil.copy2(src,dst)
 publisher=r.get('publisher') or 'Perpustakaan Anarkis'
 desc=f"Sumber: {r['detail_url']}. Teks tersedia melalui Perpustakaan Anarkis. {BASIS}"
 keywords='; '.join(dedupe((r.get('topics') or '').split(',')))
 embed_epub_metadata(str(dst),title=r['title'],author=r.get('authors') or 'Anonim',subject=keywords,description=desc,keywords=keywords,publisher=publisher,publication_date=date(r.get('pubdate')))
 with zipfile.ZipFile(dst) as z:
  assert z.testzip() is None and z.namelist()[0]=='mimetype'
 out.append({**r,'prepared_path':str(dst),'publisher_used':publisher,'date_used':date(r.get('pubdate')),'description_used':desc,'keywords_used':keywords,'prepared_bytes':dst.stat().st_size})
 print(r['title'],'->',dst.stat().st_size,flush=True)
(OUT/'manifest.json').write_text(json.dumps(out,ensure_ascii=False,indent=2))
print('prepared',len(out))
