#!/usr/bin/env python3
"""Serial, resumable ICW PDF upload with exact-title/format guards."""
from __future__ import annotations
import fcntl,json,os,re,time
from pathlib import Path
import requests
import upload_sea as U
import upload_ypkp1965 as Legacy

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'output'/'antikorupsi_laporan_akhir_tahun'
MANIFEST=OUT/'books_manifest.json'; LOG=OUT/'upload_log.jsonl'; LOCK=OUT/'upload.lock'; UA='Hermes-Upload/1.0'

def log(row):
 row['ts']=time.strftime('%Y-%m-%dT%H:%M:%S'); open(LOG,'a',encoding='utf-8').write(json.dumps(row,ensure_ascii=False)+'\n')
def done():
 d={}
 if LOG.exists():
  for l in LOG.read_text().splitlines():
   try:r=json.loads(l);d[r['year']]=r
   except Exception:pass
 return d
def session():
 s=requests.Session();s.headers['User-Agent']=UA
 for n,v in U.load_cookies().items():s.cookies.set(n,v,domain='.taratsa.id');s.cookies.set(n,v,domain='pustaka.taratsa.id')
 return s
def main():
 lock=open(LOCK,'w')
 try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except OSError: print('another uploader running');return 0
 rows=json.load(open(MANIFEST)); old=done(); q=[r for r in rows if old.get(r['year'],{}).get('status') not in ('uploaded','exists')]
 print('manifest',len(rows),'queue',len(q),flush=True); s=session(); counts={'uploaded':0,'exists':0,'failed':0,'transient':0}
 for n,r in enumerate(q,1):
  title=r['title']; year=r['year']; path=r['file']
  try:d=U.check(s,title,'pdf')
  except U.TransientCheckError as e:log({'year':year,'title':title,'status':'check_transient','error':str(e)});counts['transient']+=1;continue
  if U.already_has_format(d):log({'year':year,'title':title,'status':'exists'});counts['exists']+=1;continue
  try:
   out=Legacy.upload_file(s,path); body=out.get('body'); bid=body.get('book_id') if isinstance(body,dict) else None
   if out.get('http') != 200 or not bid: raise RuntimeError(f'upload failed http={out.get("http")} body={str(body)[:180]}')
   if not U.book_has_format(s,int(bid),'pdf'): raise RuntimeError(f'book {bid} lacks pdf after upload')
   log({'year':year,'title':title,'status':'uploaded','book_id':int(bid)});counts['uploaded']+=1;print(n,year,bid,flush=True)
  except Exception as e:log({'year':year,'title':title,'status':'failed','error':str(e)[:240]});counts['failed']+=1
  time.sleep(4)
 print('done',counts)
 return 0
if __name__=='__main__':raise SystemExit(main())
