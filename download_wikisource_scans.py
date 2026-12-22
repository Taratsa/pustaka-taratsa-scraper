#!/usr/bin/env python3
"""Download remaining Wikisource scans, resuming by stable index title."""
from __future__ import annotations
import fcntl, hashlib,json,os,re,time
from pathlib import Path
import requests
from pypdf import PdfReader
ROOT=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper');OUT=ROOT/'output/wikisource_indeks_terbitan_berkala';INV=OUT/'inventory_enriched.jsonl';FILES=OUT/'files';DL=OUT/'download_manifest.jsonl';UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
def slug(v):return re.sub(r'[^a-z0-9]+','-',v.lower()).strip('-')[:100]
def goodrow(x):return x.get('status')=='ok'
def main():
 import argparse
 ap=argparse.ArgumentParser();ap.add_argument('--delay',type=float,default=2.0);ap.add_argument('--limit',type=int,default=0);a=ap.parse_args();FILES.mkdir(exist_ok=True)
 lock=open(OUT/'.download.lock','w')
 try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except OSError: print('another scan downloader is running; exiting'); return
 rows=[json.loads(l) for l in INV.read_text().splitlines() if l.strip()];done={}
 if DL.exists():
  for l in DL.read_text().splitlines():
   try:
    x=json.loads(l)
    if goodrow(x) and Path(x.get('downloaded_path','')).exists():done[x['index_title']]=x
   except:pass
 queue=[r for r in rows if r['index_title'] not in done];queue=queue[:a.limit or None];print(f'rows={len(rows)} done={len(done)} queue={len(queue)}',flush=True)
 s=requests.Session();s.headers['User-Agent']=UA
 with DL.open('a',encoding='utf-8') as log:
  for i,r in enumerate(queue,1):
   ext=Path(r['original_url'].split('?',1)[0]).suffix.lower();name=slug(r['index_title'])+'-'+hashlib.sha256(r['index_title'].encode()).hexdigest()[:10]+ext;dest=FILES/name;part=dest.with_suffix(ext+'.part');x=dict(r);x.update({'downloaded_path':str(dest),'file_name':name})
   try:
    if not dest.exists():
     part.unlink(missing_ok=True)
     time.sleep(a.delay)
     with s.get(r['original_url'],timeout=900,stream=True) as q:
      q.raise_for_status()
      with part.open('wb') as f:
       for c in q.iter_content(1024*1024):
        if c:f.write(c)
     b=part.read_bytes()[:16]
     if ext=='.pdf':
      if not b.startswith(b'%PDF-'):raise RuntimeError('bad PDF magic')
      pages=len(PdfReader(str(part),strict=False).pages)
     else:
      if not (b.startswith(b'AT&TFORM') or b.startswith(b'DJVU')):raise RuntimeError('bad DjVu magic')
      pages='djvu'
     part.replace(dest);x.update({'pages':pages})
    x.update({'status':'ok','bytes':dest.stat().st_size,'sha256':hashlib.sha256(dest.read_bytes()).hexdigest()});log.write(json.dumps(x,ensure_ascii=False)+'\n');log.flush();print(f'{i}/{len(queue)} OK {name} {x["bytes"]}',flush=True)
   except Exception as e:
    if part.exists():part.unlink()
    x.update({'status':'failed','error':repr(e)});log.write(json.dumps(x,ensure_ascii=False)+'\n');log.flush();print(f'{i}/{len(queue)} FAIL {r["title"]}: {e}',flush=True)
if __name__=='__main__':main()
