#!/usr/bin/env python3
"""Download Commons originals using probe sizes, with resumable range transfers."""
from __future__ import annotations
import fcntl,hashlib,json,os,re,time
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
import requests
ROOT=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper');OUT=ROOT/'output/wikisource_indeks_terbitan_berkala';INV=OUT/'inventory_enriched.jsonl';PROBE=OUT/'file_probe.jsonl';FILES=OUT/'files';DL=OUT/'download_manifest.jsonl';UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
def slug(v):return re.sub(r'[^a-z0-9]+','-',v.lower()).strip('-')[:100]
def fname(r):return slug(r['index_title'])+'-'+hashlib.sha256(r['index_title'].encode()).hexdigest()[:10]+Path(r['original_url'].split('?',1)[0]).suffix.lower()
def magic(p):
 b=p.read_bytes()[:16];return b.startswith(b'%PDF-') or b.startswith(b'AT&TFORM') or b.startswith(b'DJVU')
def dig(p):
 h=hashlib.sha256();
 with p.open('rb') as f:
  for c in iter(lambda:f.read(1024*1024),b''):h.update(c)
 return h.hexdigest()
def main():
 import argparse
 ap=argparse.ArgumentParser();ap.add_argument('--workers',type=int,default=2);ap.add_argument('--delay',type=float,default=2);ap.add_argument('--limit',type=int,default=0);a=ap.parse_args();FILES.mkdir(exist_ok=True)
 lk=open(OUT/'.download-probe.lock','w')
 try:fcntl.flock(lk,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except OSError:print('another downloader running');return
 rows=[json.loads(l) for l in INV.read_text().splitlines() if l.strip()]; sizes={}
 for l in PROBE.read_text().splitlines():
  try:
   x=json.loads(l); typ=(x.get('content_type') or '').lower(); size=int(x.get('size') or 0)
   if x.get('http')==200 and size and (typ.startswith('application/pdf') or typ.startswith('image/vnd.djvu')):sizes[x['index_title']]=size
  except:pass
 done={}
 for l in DL.read_text().splitlines() if DL.exists() else []:
  try:
   x=json.loads(l);p=Path(x.get('downloaded_path',''))
   if x.get('status')=='ok' and p.exists() and magic(p) and p.stat().st_size==int(x.get('expected_bytes') or x.get('bytes') or 0):done[x['index_title']]=x
  except:pass
 for r in rows:
  p=FILES/fname(r); target=sizes.get(r['index_title'])
  if r['index_title'] not in done and p.exists() and magic(p) and (not target or p.stat().st_size==target):done[r['index_title']]={'index_title':r['index_title']}
 queue=[r for r in rows if r['index_title'] not in done and r['index_title'] in sizes]
 if a.limit:queue=queue[:a.limit]
 print(f'rows={len(rows)} sized={len(sizes)} done={len(done)} queue={len(queue)}',flush=True)
 def one(r):
  p=FILES/fname(r);part=Path(str(p)+'.part');target=sizes[r['index_title']]
  try:
   start=part.stat().st_size if part.exists() else 0
   if start>target:part.unlink();start=0
   for attempt in range(8):
    if attempt:time.sleep(min(90,5*attempt))
    h={'User-Agent':UA,'Range':f'bytes={start}-'}
    try:
     with requests.get(r['original_url'],headers=h,stream=True,timeout=(30,900),allow_redirects=True) as q:
      q.raise_for_status(); mode='ab' if start and q.status_code==206 else 'wb'
      if mode=='wb':start=0
      with part.open(mode) as f:
       for c in q.iter_content(1024*1024):
        if c:f.write(c)
    except Exception:
     if attempt==7:raise
     continue
    if part.stat().st_size==target and magic(part):part.replace(p);return dict(r,status='ok',downloaded_path=str(p),file_name=p.name,bytes=target,expected_bytes=target,sha256=dig(p))
    start=part.stat().st_size
   raise RuntimeError(f'incomplete {start}/{target}')
  except Exception as e:
   return dict(r,status='failed',downloaded_path=str(p),file_name=p.name,error=repr(e))
 with DL.open('a') as log,ThreadPoolExecutor(max_workers=min(2,max(1,a.workers))) as pool:
  fs=[pool.submit(one,r) for r in queue]
  for i,f in enumerate(as_completed(fs),1):
   x=f.result();log.write(json.dumps(x,ensure_ascii=False)+'\n');log.flush();print(f'{i}/{len(queue)} {x["status"]} {x["index_title"]} {x.get("bytes",x.get("error"))}',flush=True)
 print('done')
if __name__=='__main__':main()
