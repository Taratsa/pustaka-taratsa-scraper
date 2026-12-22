#!/usr/bin/env python3
"""Upload prepared Bambang Khusen PDFs; exact PDF dedupe, resumable log, live verification."""
from __future__ import annotations
import fcntl, hashlib, json, time
from pathlib import Path
import requests
ROOT=Path(__file__).resolve().parent; OUT=ROOT/'output/bambangkhusen'; PREP=OUT/'prepared'; LOG=OUT/'upload_manifest.jsonl'; LOCK=OUT/'upload.lock'; BASE='https://pustaka.taratsa.id'; UA='Hermes-Upload/1.0'

def cookies():
 p=Path.home()/'.hermes/skills/productivity/pustaka-taratsa-upload/cookies.env'; d={}
 for line in p.read_text().splitlines():
  if '=' in line and not line.lstrip().startswith('#'):
   k,v=line.split('=',1); d[k.strip()]=v.strip()
 return d

def session():
 s=requests.Session(); s.headers['User-Agent']=UA
 for k,v in cookies().items(): s.cookies.set(k,v,domain='.taratsa.id'); s.cookies.set(k,v,domain='pustaka.taratsa.id')
 return s

def exact(d):
 for x in d.get('results',[]) or []:
  if x.get('exact_match') and 'pdf' in {str(f).lower() for f in (x.get('formats') or [])}: return x
 return None

def check(s,title):
 r=s.get(BASE+'/api/webhook/check',params={'title':title,'format':'pdf'},timeout=60)
 if r.status_code!=200: raise RuntimeError(f'check HTTP {r.status_code}: {r.text[:180]}')
 return r.json()

def upload(s,p):
 with p.open('rb') as f: r=s.post(BASE+'/api/webhook/upload',files={'file':(p.name,f,'application/pdf')},timeout=900)
 try:b=r.json()
 except Exception:b={'text':r.text[:300]}
 return r.status_code,b

def verify(s,bid):
 for _ in range(3):
  r=s.get(f'{BASE}/read/{bid}/pdf',timeout=120,stream=True); st=r.status_code; r.close()
  if st in (200,301): return st
  time.sleep(5)
 return st

rows=[json.loads(x) for x in (OUT/'prepare_manifest.jsonl').read_text().splitlines() if x.strip() and '"status": "prepared"' in x]
done={}
if LOG.exists():
 for x in LOG.read_text().splitlines():
  if x.strip():
   r=json.loads(x); done[r['file']]=r
with LOCK.open('w') as lh:
 fcntl.flock(lh,fcntl.LOCK_EX|fcntl.LOCK_NB)
 s=session(); queue=[r for r in rows if done.get(r['file'],{}).get('status') not in ('uploaded','exists')]
 print(f'manifest=67 prepared=66 held=1 prior={len(done)} queue={len(queue)}',flush=True)
 with LOG.open('a',encoding='utf8') as lg:
  for n,row in enumerate(queue,1):
   p=Path(row['path']); rec={'file':row['file'],'title':row['title'],'path':str(p),'sha256':row.get('prepared_sha256')}
   try:
    ex=None
    for a in range(4):
     try: ex=exact(check(s,row['title'])); break
     except Exception:
      if a==3: raise
      time.sleep(10*(a+1))
    if ex:
     rec.update(status='exists',book_id=ex.get('book_id')); print(n,'EXISTS',ex.get('book_id'),row['title'],flush=True)
    else:
     code,body=None,None
     for a in range(4):
      code,body=upload(s,p)
      if code==200 and isinstance(body,dict) and body.get('book_id'): break
      if code in (401,403): raise SystemExit(f'auth HTTP {code}')
      time.sleep(20*(a+1))
     bid=body.get('book_id') if isinstance(body,dict) else None
     if code!=200 or not bid: raise RuntimeError(f'upload HTTP {code} body={body}')
     st=verify(s,int(bid)); rec.update(status='uploaded' if st in (200,301) else 'unverified',book_id=bid,http=code,verify_http=st,echo={k:body.get(k) for k in ('title','author','publisher','pubdate','languages','description','tags')})
     if st not in (200,301): raise RuntimeError(f'format verification HTTP {st}')
     print(n,'UPLOADED',bid,'verify=',st,row['title'],flush=True)
    lg.write(json.dumps(rec,ensure_ascii=False)+'\n');lg.flush()
   except SystemExit: raise
   except Exception as e:
    rec.update(status='failed',error=repr(e));lg.write(json.dumps(rec,ensure_ascii=False)+'\n');lg.flush();print(n,'FAILED',row['title'],e,flush=True)
    if 'HTTP 401' in str(e) or 'HTTP 403' in str(e): break
    if 'database is locked' in str(e): time.sleep(20)
   time.sleep(4)
print('done',flush=True)
