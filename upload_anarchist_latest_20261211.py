#!/usr/bin/env python3
"""Upload current anarchist latest EPUBs with exact dedupe and verification."""
from __future__ import annotations
import fcntl, hashlib, importlib.util, json, time, zipfile
from pathlib import Path
import requests
ROOT=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper'); OUT=ROOT/'output/anarchist_latest_20261211'; LOG=OUT/'upload_manifest.jsonl'; LOCK=OUT/'upload.lock'
spec=importlib.util.spec_from_file_location('u',ROOT/'upload_kaoem.py'); u=importlib.util.module_from_spec(spec); assert spec.loader; spec.loader.exec_module(u)

def exact_epub(d):
 for x in d.get('results',[]) or []:
  if x.get('exact_match') and (x.get('has_format') is True or 'epub' in {str(v).lower() for v in (x.get('formats') or [])}): return x
 return None

def upload(s,p):
 with p.open('rb') as f:
  r=s.post(u.BASE+'/api/webhook/upload',files={'file':(p.name,f,'application/epub+zip')},timeout=300)
 try:b=r.json()
 except Exception:b={'text':r.text[:300]}
 return r.status_code,b

def verify(s,bid):
 r=s.get(f'{u.BASE}/show/{bid}/epub',timeout=300,stream=True); cl=r.headers.get('content-length'); r.close()
 r2=s.get(f'{u.BASE}/read/{bid}/epub',timeout=120,stream=True); read=r2.status_code; r2.close()
 return read,r.status_code,int(cl or 0)
rows=json.load(open(OUT/'manifest.json')); s=u.make_session(); lock=open(LOCK,'w'); fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
with LOG.open('a') as log:
 for n,row in enumerate(rows,1):
  p=Path(row['prepared_path']); title=row['title']; rec={'slug':row['slug'],'title':title,'path':str(p),'bytes':p.stat().st_size}
  try:
   ex=exact_epub(u.check(s,title))
   if ex: rec.update(status='exists',book_id=ex.get('book_id')); print(n,'EXISTS',ex.get('book_id'),title,flush=True)
   else:
    code,b=upload(s,p); bid=b.get('book_id') if isinstance(b,dict) else None
    if code!=200 or not bid: raise RuntimeError(f'upload HTTP {code} body={b}')
    read,show,cl=verify(s,int(bid)); sha=hashlib.sha256(p.read_bytes()).hexdigest()
    if read!=200 or show!=200 or cl!=p.stat().st_size: raise RuntimeError(f'verify read={read} show={show} length={cl}')
    rec.update(status='uploaded',book_id=bid,http=code,read_http=read,show_http=show,show_bytes=cl,sha256=sha)
    print(n,'UPLOADED',bid,'read=',read,'show=',show,'bytes=',cl,title,flush=True)
  except Exception as e:
   rec.update(status='failed',error=repr(e)); print(n,'FAILED',title,str(e)[:180],flush=True)
  log.write(json.dumps(rec,ensure_ascii=False)+'\n'); log.flush(); time.sleep(3)
print('done')
