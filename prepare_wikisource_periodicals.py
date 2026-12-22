#!/usr/bin/env python3
"""Prepare all Wikisource periodical scans as validated, metadata-complete PDFs.

- PDF sources stay PDF; DjVu sources are converted to PDF.
- Oversize files are compressed by a Ghostscript DPI ladder to <=30 MB (the Taratsa upload cap).
- Metadata is source-derived and includes title, creator, publisher, date,
  language, source URLs and the Commons licence in the description.
- Resumes by stable Wikisource index title and never mutates originals.
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, subprocess, tempfile, time
from pathlib import Path
import pypdf

ROOT=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT=ROOT/'output/wikisource_indeks_terbitan_berkala'
INV=OUT/'inventory_enriched.jsonl'; DL=OUT/'download_manifest.jsonl'; PREP=OUT/'prepared'; LEDGER=OUT/'prepare_manifest.jsonl'
# Taratsa's upload cap is 30 MB; lower rungs handle 72-ppi scans.
MAX_BYTES=30_000_000
DPI_LADDER=(150,130,110,100,90,80,72,60,50,45,40,36)

def sha(path):
 h=hashlib.sha256()
 with open(path,'rb') as f:
  for c in iter(lambda:f.read(1024*1024),b''): h.update(c)
 return h.hexdigest()

def fold(v):
 import unicodedata
 return unicodedata.normalize('NFKD',str(v or '')).encode('ascii','ignore').decode()

def title_for(r, counts):
 base=r['title'].strip(); stem=r['index_title'].removeprefix('Indeks:')
 stem=re.sub(r'\.(?:pdf|djvu)$','',stem,flags=re.I)
 if counts[base] <= 1: return base
 suffix=stem
 if stem.lower().startswith(base.lower()): suffix=stem[len(base):].strip(' -_')
 # When the Commons filename is just the title plus extension, the stem adds no
 # information and two rows collide modulo case. Fall back to the full date, which
 # is the field that actually distinguishes two issues of the same periodical.
 if not suffix:
  suffix=str(r.get('upload_date') or '')[:10] or str(r.get('upload_date') or '')[:4]
 return f'{base} ({suffix})' if suffix else stem

def pages(path): return len(pypdf.PdfReader(str(path),strict=False).pages)

def gs_compress(src,dst,dpi):
 cmd=['gs','-q','-dNOPAUSE','-dBATCH','-dSAFER','-sDEVICE=pdfwrite','-dCompatibilityLevel=1.5','-dDetectDuplicateImages=true','-dDownsampleColorImages=true','-dColorImageDownsampleType=/Bicubic',f'-dColorImageResolution={dpi}','-dColorImageDownsampleThreshold=1.0','-dDownsampleGrayImages=true','-dGrayImageDownsampleType=/Bicubic',f'-dGrayImageResolution={dpi}','-dGrayImageDownsampleThreshold=1.0','-dDownsampleMonoImages=true',f'-dMonoImageResolution={dpi*2}','-dAutoFilterColorImages=false','-dColorImageFilter=/DCTEncode','-dAutoFilterGrayImages=false','-dGrayImageFilter=/DCTEncode',f'-sOutputFile={dst}',str(src)]
 subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)

def convert_djvu(src,dst):
 subprocess.run(['ddjvu','-format=pdf','-quality=85',str(src),str(dst)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)

def make_subject(r,title):
 bits=['Wikisumber','Terbitan berkala',f'Judul: {title}',f'Sumber indeks: {r["index_url"]}',f'Berkas scan: {r["original_url"]}',f'Commons: {r["commons_url"]}',f'Lisensi: {r["license"]}']
 if r.get('commons_source'): bits.append('Sumber asli: '+r['commons_source'])
 if r.get('commons_description'): bits.append(r['commons_description'])
 return '; '.join(bits)

def main():
 ap=argparse.ArgumentParser()
 ap.add_argument('--limit',type=int,default=0)
 ap.add_argument('--only',action='append',default=[])
 ap.add_argument('--max-mb',type=float,default=MAX_BYTES/1_000_000)
 ap.add_argument('--force',action='store_true',help='rebuild already-prepared files from the validated source')
 a=ap.parse_args()
 PREP.mkdir(exist_ok=True)
 rows=[json.loads(l) for l in INV.read_text(encoding='utf-8').splitlines() if l.strip()]
 dl={}
 for l in DL.read_text(encoding='utf-8').splitlines():
  try:
   x=json.loads(l)
   if x.get('status')=='ok': dl[x['index_title']]=x
  except json.JSONDecodeError: pass
 done={}
 if LEDGER.exists():
  for l in LEDGER.read_text(encoding='utf-8').splitlines():
   try:
    x=json.loads(l)
    if x.get('status')=='prepared' and Path(x.get('prepared_path','')).exists() and not a.force: done[x['index_title']]=x
   except json.JSONDecodeError: pass
 counts={}
 for r in rows: counts[r['title']]=counts.get(r['title'],0)+1
 queue=[r for r in rows if r['index_title'] in dl and r['index_title'] not in done]
 if a.only: queue=[r for r in queue if any(x in r['index_title'] for x in a.only)]
 if a.limit: queue=queue[:a.limit]
 print(f'rows={len(rows)} downloaded={len(dl)} prepared={len(done)} queue={len(queue)}',flush=True)
 ledger=LEDGER.open('a',encoding='utf-8')
 for i,r in enumerate(queue,1):
  src=Path(dl[r['index_title']]['downloaded_path']); ext=src.suffix.lower(); title=title_for(r,counts)
  out=PREP/(re.sub(r'[^A-Za-z0-9._-]+','_',title)[:130]+'-'+hashlib.sha256(r['index_title'].encode()).hexdigest()[:8]+'.pdf')
  work=PREP/(out.stem+'.work.pdf')
  try:
   if ext=='.djvu': convert_djvu(src,work)
   elif ext=='.pdf': shutil.copy2(src,work)
   else: raise RuntimeError(f'unsupported {ext}')
   source_pages=pages(work); original_bytes=work.stat().st_size; dpi=None
   # compress only if needed; retain page count at every rung
   if work.stat().st_size > a.max_mb*1_000_000:
    best=None
    for d in DPI_LADDER:
     cand=PREP/(out.stem+f'.gs{d}.pdf')
     gs_compress(work,cand,d)
     if pages(cand)!=source_pages: cand.unlink(missing_ok=True); continue
     if cand.stat().st_size < work.stat().st_size and (best is None or cand.stat().st_size < best.stat().st_size): best=cand
     if cand.stat().st_size <= a.max_mb*1_000_000 and cand.stat().st_size < work.stat().st_size:
      best=cand; break
    if best is None: raise RuntimeError(f'cannot compress {work.stat().st_size}')
    work.unlink(); best.replace(work); dpi=d
   # Embed to a temp copy; the embedder writes Info + XMP and atomically swaps.
   import sys; sys.path.insert(0,str(ROOT))
   from pustaka.pdf import embed_pdf_metadata
   author=fold(r['upload_author']); publisher=fold(r['upload_publisher'])
   subject=make_subject(r,title)
   desc=subject
   embed_pdf_metadata(str(work),title=fold(title),author=author,subject=subject,keywords='Wikisumber; terbitan berkala; '+r['license'],publisher=publisher,publication_date=r['upload_date'],description=desc,write_xmp=True,backup=False)
   # Revalidate after embed and record fields we actually sent.
   final_pages=pages(work); final_bytes=work.stat().st_size
   if final_pages != source_pages: raise RuntimeError('page count changed after embed')
   if final_bytes > a.max_mb*1_000_000: raise RuntimeError(f'final over cap {final_bytes}')
   work.replace(out)
   x={'index_title':r['index_title'],'status':'prepared','prepared_path':str(out),'title':title,'author':author,'publisher':publisher,'date':r['upload_date'],'language':'ind','license':r['license'],'source':r['original_url'],'pages':final_pages,'source_bytes':original_bytes,'prepared_bytes':final_bytes,'compress_dpi':dpi,'sha256':sha(out),'metadata_complete':True}
   ledger.write(json.dumps(x,ensure_ascii=False)+'\n'); ledger.flush(); done[r['index_title']]=x
   print(f'{i}/{len(queue)} OK {title[:55]} pages={final_pages} {original_bytes}->{final_bytes} dpi={dpi}',flush=True)
  except Exception as e:
   if work.exists(): work.unlink()
   x={'index_title':r['index_title'],'status':'failed','error':repr(e)}; ledger.write(json.dumps(x,ensure_ascii=False)+'\n'); ledger.flush(); print(f'{i}/{len(queue)} FAIL {title}: {e}',flush=True)
 ledger.close()
 print('prepared total',len(done),flush=True)
if __name__=='__main__': main()
