#!/usr/bin/env python3
"""Build OCR-safe, compressed derivatives of the remaining Wikisource PDFs.

This is deliberately conservative:
- text-layer PDFs are copied unchanged;
- scans <=10 MB are copied unchanged;
- a derivative is accepted only when it is smaller than the source and its
  sampled TurboOCR output has min token-set Jaccard >=0.90 and no page has
  fewer than 80% of the source OCR tokens;
- when no candidate passes, the original prepared PDF is copied unchanged.
The source prepared PDFs and all uploaded files remain untouched.
"""
from __future__ import annotations
import argparse, fcntl, hashlib, io, json, re, shutil, statistics, subprocess, tempfile
from pathlib import Path
import pikepdf
import requests
from pypdf import PdfReader

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'output/wikisource_indeks_terbitan_berkala'
PREP=OUT/'prepare_manifest.jsonl'; AUDIT=OUT/'ocr_compression_audit.jsonl'
DEST=OUT/'ocr_prepared'; LOG=OUT/'ocr_compression_manifest.jsonl'; LOCK=OUT/'ocr_compression.lock'
OCR_URL='http://100.73.167.16:8020/ocr/raw'; MAX_BYTES=30_000_000
MIN_JACCARD=0.90; MIN_TOKEN_RATIO=0.80; OPTIMIZE_OVER=10_000_000
DIRECT_QUALITY=(95,90,85,80,75,70,65)

def latest(path):
 out={}
 for line in path.read_text(encoding='utf-8').splitlines():
  if line.strip():
   r=json.loads(line)
   if r.get('status')=='prepared': out[r['index_title']]=r
 return out

def audit_rows():
 out={}
 for line in AUDIT.read_text(encoding='utf-8').splitlines():
  if line.strip(): out[json.loads(line)['index_title']]=json.loads(line)
 return out

def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
 return h.hexdigest()

def safe_name(title,index_title):
 stem=re.sub(r'[^A-Za-z0-9._-]+','_',title).strip('._')[:130]
 return stem+'-'+hashlib.sha256(index_title.encode()).hexdigest()[:8]+'.pdf'

def tokens(text): return set(re.findall(r'[a-z0-9]+',(text or '').lower()))
def jaccard(a,b):
 x,y=tokens(a),tokens(b)
 return 1.0 if not x and not y else 0.0 if not x or not y else len(x&y)/len(x|y)

def render(pdf,page,work):
 stem=work/(pdf.stem+f'-p{page}')
 subprocess.run(['pdftoppm','-f',str(page),'-l',str(page),'-scale-to','1100','-png','-singlefile',str(pdf),str(stem)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
 return Path(str(stem)+'.png')

def ocr(image):
 r=requests.post(OCR_URL,data=image.read_bytes(),headers={'Content-Type':'image/png'},timeout=300)
 r.raise_for_status(); return '\n'.join(x.get('text','') for x in r.json().get('results',[]))

def direct(src,dst,q):
 changed=0; skipped=0
 with pikepdf.open(src) as pdf:
  seen=set()
  for page in pdf.pages:
   for name,obj in list(page.Resources.get('/XObject',{}).items()):
    if obj.get('/Subtype') != pikepdf.Name('/Image'): continue
    if obj.objgen in seen: continue
    seen.add(obj.objgen); filt=str(obj.get('/Filter',''))
    if obj.get('/ImageMask') is True or '/SMask' in obj or any(x in filt for x in ('JPXDecode','JBIG2Decode','CCITTFaxDecode')):
     skipped+=1; continue
    try:
     pil=pikepdf.PdfImage(obj).as_pil_image(apply_decode_array=True,apply_mask=False)
     if pil.mode in ('1','L','P'): pil=pil.convert('L'); cs=pikepdf.Name('/DeviceGray')
     else: pil=pil.convert('RGB'); cs=pikepdf.Name('/DeviceRGB')
     buf=io.BytesIO(); pil.save(buf,format='JPEG',quality=q,optimize=True,progressive=False,subsampling=0)
     obj.write(buf.getvalue(),filter=pikepdf.Name('/DCTDecode')); obj['/Width']=pil.width; obj['/Height']=pil.height; obj['/ColorSpace']=cs; obj['/BitsPerComponent']=8
     for k in ('/DecodeParms','/ImageMask'):
      if k in obj: del obj[k]
     changed+=1
    except Exception: skipped+=1
  pdf.save(dst)
 return changed,skipped

def gs(src,dst,dpi):
 subprocess.run(['gs','-q','-dNOPAUSE','-dBATCH','-dSAFER','-sDEVICE=pdfwrite','-dCompatibilityLevel=1.5','-dDetectDuplicateImages=true','-dDownsampleColorImages=true','-dColorImageDownsampleType=/Bicubic',f'-dColorImageResolution={dpi}','-dColorImageDownsampleThreshold=1.0','-dDownsampleGrayImages=true','-dGrayImageDownsampleType=/Bicubic',f'-dGrayImageResolution={dpi}','-dGrayImageDownsampleThreshold=1.0','-dDownsampleMonoImages=true',f'-dMonoImageResolution={dpi*2}','-dAutoFilterColorImages=false','-dColorImageFilter=/DCTEncode','-dAutoFilterGrayImages=false','-dGrayImageFilter=/DCTEncode','-dJPEGQ=90',f'-sOutputFile={dst}',str(src)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)

def copy_metadata(src,dst):
 # pikepdf refuses to save over the file it opened as input. Save to a
 # neighboring temporary file, then atomically replace the destination.
 tmp=dst.with_name(dst.name+'.meta-tmp.pdf')
 try:
  with pikepdf.open(src) as s,pikepdf.open(dst) as d:
   for k,v in s.docinfo.items(): d.docinfo[k]=v
   if '/Metadata' in s.Root:
    st=d.make_stream(s.Root.Metadata.read_bytes())
    for k in ('/Type','/Subtype'):
     if k in s.Root.Metadata: st[k]=s.Root.Metadata[k]
    d.Root.Metadata=st
   d.save(tmp)
  tmp.replace(dst)
 finally:
  tmp.unlink(missing_ok=True)

def pages(p): return len(PdfReader(str(p),strict=False).pages)

def main():
 ap=argparse.ArgumentParser(); ap.add_argument('--limit',type=int,default=0); ap.add_argument('--only',action='append',default=[]); ap.add_argument('--min-jaccard',type=float,default=MIN_JACCARD); ap.add_argument('--min-token-ratio',type=float,default=MIN_TOKEN_RATIO); a=ap.parse_args()
 DEST.mkdir(exist_ok=True); rows=latest(PREP); audits=audit_rows(); done={}
 if LOG.exists():
  for line in LOG.read_text(encoding='utf-8').splitlines():
   if line.strip():
    r=json.loads(line)
    if r.get('status') in ('prepared','preserved') and Path(r.get('path','')).exists(): done[r['index_title']]=r
 queue=[r for k,r in rows.items() if k in audits and k not in done]
 if a.only: queue=[r for r in rows.values() if any(s in r['index_title'] or s in r['title'] for s in a.only)]
 if a.limit: queue=queue[:a.limit]
 print(f'rows={len(rows)} queue={len(queue)} existing={len(done)}',flush=True)
 with LOCK.open('w') as lk:
  fcntl.flock(lk,fcntl.LOCK_EX|fcntl.LOCK_NB)
  with LOG.open('a',encoding='utf-8') as log:
   for i,row in enumerate(queue,1):
    src=Path(row['prepared_path']); audit=audits[row['index_title']]; out=DEST/safe_name(row['title'],row['index_title'])
    try:
     pc=pages(src); method='preserved'; chosen=src; chosen_score=None; chosen_ratio=None; chosen_size=src.stat().st_size
     if not audit.get('text_layer') and src.stat().st_size>OPTIMIZE_OVER:
      probe=sorted({max(1,pc//5),max(1,pc//2),max(1,pc-pc//5)})
      with tempfile.TemporaryDirectory(dir=DEST) as td0:
       td=Path(td0); base={p:ocr(render(src,p,td)) for p in probe}; candidates=[]
       # Native image-stream recompression: try aggressive qualities first but
       # accept only a smaller, OCR-safe output.
       for q in DIRECT_QUALITY:
        c=td/f'direct-q{q}.pdf'; direct(src,c,q)
        if c.stat().st_size>=src.stat().st_size or pages(c)!=pc: continue
        scores=[]
        for p in probe:
         got=ocr(render(c,p,td)); b=base[p]; bt=len(tokens(b)); gt=len(tokens(got)); scores.append((jaccard(b,got),gt/bt if bt else 1.0))
        mn=min(x[0] for x in scores); tr=min(x[1] for x in scores)
        if mn>=a.min_jaccard and tr>=a.min_token_ratio: candidates.append((c.stat().st_size,c,'direct',q,mn,tr))
       # Low tagged-ppi scans often compress far better with Ghostscript,
       # without reducing the effective OCR resolution below the source.
       ppi=float(audit.get('image_ppi_median') or 0)
       if ppi and ppi<=130:
        rungs=[]
        for x in (round(ppi),96,90,80,72):
         if x>=36 and x not in rungs:rungs.append(x)
        for dpi in rungs:
         c=td/f'gs-{dpi}.pdf'; gs(src,c,dpi)
         if c.stat().st_size>=src.stat().st_size or pages(c)!=pc: continue
         scores=[]
         for p in probe:
          got=ocr(render(c,p,td)); b=base[p]; bt=len(tokens(b)); gt=len(tokens(got)); scores.append((jaccard(b,got),gt/bt if bt else 1.0))
         mn=min(x[0] for x in scores); tr=min(x[1] for x in scores)
         if mn>=a.min_jaccard and tr>=a.min_token_ratio: candidates.append((c.stat().st_size,c,'gs',dpi,mn,tr))
       if candidates:
        chosen_size,chosen,kind,level,chosen_score,chosen_ratio=min(candidates,key=lambda x:x[0]); method=f'{kind}-{level}'
        # Copy chosen out of tempdir before it is deleted.
        held=DEST/(out.stem+'.candidate.pdf'); shutil.copy2(chosen,held); chosen=held
     if chosen is src: shutil.copy2(src,out)
     else: shutil.copy2(chosen,out)
     if method!='preserved': copy_metadata(src,out)
     candidate_hold = DEST/(out.stem+'.candidate.pdf')
     if candidate_hold.exists() and candidate_hold != out: candidate_hold.unlink()

     if pages(out)!=pc: raise RuntimeError('page count changed')
     if out.stat().st_size>MAX_BYTES: raise RuntimeError(f'over cap {out.stat().st_size}')
     rec={'index_title':row['index_title'],'status':'prepared' if method!='preserved' else 'preserved','path':str(out),'title':row['title'],'pages':pc,'source_path':str(src),'source_bytes':src.stat().st_size,'prepared_bytes':out.stat().st_size,'method':method,'ocr_min_jaccard':chosen_score,'ocr_min_token_ratio':chosen_ratio,'sha256':sha(out),'metadata_complete':True}
     log.write(json.dumps(rec,ensure_ascii=False)+'\n');log.flush();print(f'{i}/{len(queue)} OK {row["title"][:70]} {src.stat().st_size}->{out.stat().st_size} {method}',flush=True)
    except Exception as e:
     out.unlink(missing_ok=True); print(f'{i}/{len(queue)} FAIL {row["title"]}: {e}',flush=True);log.write(json.dumps({'index_title':row['index_title'],'status':'failed','title':row['title'],'error':repr(e)})+'\n');log.flush()
 print('done',flush=True)
if __name__=='__main__':main()
