#!/usr/bin/env python3
"""Download, validate, enrich metadata, and upload eligible Wikisource periodicals."""
from __future__ import annotations
import argparse, hashlib, html, json, os, re, sys, time, unicodedata, zipfile
from pathlib import Path
import requests
from lxml import etree

ROOT=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT=ROOT/'output/wikisource_indeks_terbitan_berkala'
INV=OUT/'inventory.jsonl'; FILES=OUT/'files'; PREP=OUT/'prepared'; LOG=OUT/'upload_log.jsonl'
UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
TUA='Hermes-Upload/1.0'; BASE='https://pustaka.taratsa.id'


def fold(v):
 v=html.unescape(v or '').translate(str.maketrans({'–':'-','—':'-','‘':"'",'’':"'",'“':'"','”':'"'}))
 return unicodedata.normalize('NFKD',v).encode('ascii','ignore').decode()

def slug(v):
 return re.sub(r'[^a-z0-9]+','-',fold(v).lower()).strip('-')[:100]

def parse_year(row):
 m=re.search(r'\b(1[5-9]\d{2}|20\d{2})\b',str(row.get('year') or '')+' '+str(row.get('title') or '')+' '+str(row.get('commons_date') or ''))
 return m.group(1) if m else ''

def source_desc(row):
 parts=[f"Sumber Wikisource: {row['index_url']}", f"Sumber scan: {row.get('commons_url','')}", f"Berkas asli: {row.get('original_url','')}"]
 if row.get('commons_source'): parts.append('Sumber asli: '+row['commons_source'])
 if row.get('commons_description'): parts.append(row['commons_description'])
 parts.append('Lisensi: '+row.get('license',''))
 return ' '.join(x for x in parts if x)

def build_epub(src,dst,row):
 zin=zipfile.ZipFile(src); dc='http://purl.org/dc/elements/1.1/'; opfns='http://www.idpf.org/2007/opf'
 title=fold(row['title']); author=fold(row.get('author') or row.get('commons_author') or row['publisher'] or ''); pub=fold(row.get('publisher') or row.get('commons_author') or '[s.n.]'); year=parse_year(row); date=(year+'-01-01') if year else '1900-01-01'; desc=fold(source_desc(row)); rights=fold(row.get('license',''))
 with zipfile.ZipFile(dst,'w') as zout:
  for inf in zin.infolist():
   data=zin.read(inf.filename)
   if inf.filename=='mimetype': zout.writestr(zipfile.ZipInfo('mimetype'),data,compress_type=zipfile.ZIP_STORED); continue
   if inf.filename.endswith('.opf'):
    root=etree.fromstring(data); md=root.find(f'{{{opfns}}}metadata')
    # Remove stale DC metadata but preserve accessibility and manifest-related meta.
    for el in list(md):
     if el.tag.startswith('{'+dc+'}'):
      md.remove(el)
    def add(tag,text,**attrs):
     el=etree.SubElement(md,'{'+dc+'}'+tag); el.text=text
     for k,v in attrs.items(): el.set(k,v)
    add('title',title); add('creator',author); add('publisher',pub); add('date',date); add('language','ind'); add('rights',rights); add('description',desc); add('source',row['index_url'])
    data=etree.tostring(root,xml_declaration=True,encoding='utf-8'); etree.fromstring(data)
   zout.writestr(inf.filename,data,compress_type=zipfile.ZIP_DEFLATED)
 z=zipfile.ZipFile(dst); assert z.testzip() is None and z.infolist()[0].filename=='mimetype' and z.infolist()[0].compress_type==zipfile.ZIP_STORED; etree.fromstring(z.read(next(n for n in z.namelist() if n.endswith('.opf'))))

def sess():
 from upload_sea import load_cookies
 s=requests.Session(); s.headers['User-Agent']=TUA
 for k,v in load_cookies().items(): s.cookies.set(k,v,domain='.taratsa.id'); s.cookies.set(k,v,domain='pustaka.taratsa.id')
 return s

def check(s,title):
 r=s.get(BASE+'/api/webhook/check',params={'title':title,'format':'epub'},timeout=60); r.raise_for_status(); return r.json()

def ids(d):
 return sorted({int(x['book_id']) for x in d.get('results',[]) if x.get('exact_match') and (x.get('has_format') or 'epub' in [str(f).lower() for f in x.get('formats',[])])})

def main():
 ap=argparse.ArgumentParser(); ap.add_argument('--limit',type=int,default=0); ap.add_argument('--delay',type=float,default=1.5); ap.add_argument('--upload',action='store_true'); a=ap.parse_args()
 OUT.mkdir(parents=True,exist_ok=True); FILES.mkdir(exist_ok=True); PREP.mkdir(exist_ok=True)
 rows=[json.loads(l) for l in INV.read_text().splitlines() if l.strip()]; rows=[r for r in rows if r.get('original_url')]
 s=sess(); up=[]
 for i,row in enumerate(rows[:a.limit or None],1):
  source=FILES/(slug(row['title'])+'.'+row['original_url'].rsplit('.',1)[-1].split('?')[0]); prepared=PREP/(source.stem+'.epub')
  if not source.exists():
   time.sleep(a.delay); r=requests.get(row['original_url'],headers={'User-Agent':UA},timeout=300); r.raise_for_status(); source.write_bytes(r.content)
  # Do not call PDF/DjVu scans EPUBs; package the source as an EPUB only when
  # it is already an EPUB. For PDFs/DjVu, keep them in the queue for the
  # conversion stage; no upload occurs here.
  row['downloaded_path']=str(source); row['sha256']=hashlib.sha256(source.read_bytes()).hexdigest(); row['source_bytes']=source.stat().st_size
  if source.suffix.lower()=='.epub':
   build_epub(source,prepared,row); row['prepared_path']=str(prepared); row['metadata_complete']=True
   if a.upload:
    title=row['title']; ex=ids(check(s,title))
    if not ex:
     with prepared.open('rb') as fh: resp=s.post(BASE+'/api/webhook/upload',files={'file':(prepared.name,fh,'application/epub+zip')},timeout=900)
     body=resp.json(); row['book_id']=body.get('book_id'); row['upload']=body
   up.append(row)
  # save every row incrementally
  with (OUT/'download_manifest.jsonl').open('a',encoding='utf-8') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n')
  print(f'{i}/{len(rows)} {row["title"][:60]} | {source.suffix} | {row.get("metadata_complete",False)}',flush=True)
 json.dump({'rows':len(rows),'prepared_epubs':sum(bool(r.get('prepared_path')) for r in up),'pdf_djvu_queue':sum(r.get('downloaded_path','').lower().endswith(('.pdf','.djvu')) for r in rows)},(OUT/'download_summary.json').open('w'),ensure_ascii=False,indent=2)
 print('done')
if __name__=='__main__': main()
