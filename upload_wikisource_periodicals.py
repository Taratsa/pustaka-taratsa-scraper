#!/usr/bin/env python3
"""Upload prepared Wikisource periodicals after exact PDF dedupe checks."""
from __future__ import annotations
import fcntl, hashlib, json, re, sys, time, unicodedata
from pathlib import Path
import requests

ROOT=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT=ROOT/'output/wikisource_indeks_terbitan_berkala'; PREP=OUT/'prepared'; MAN=OUT/'prepare_manifest.jsonl'; LOG=OUT/'upload_manifest.jsonl'; LOCK=OUT/'upload.lock'
BASE='https://pustaka.taratsa.id'; UA='Hermes-Upload/1.0'
lock=open(LOCK,'w')
try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
except OSError: print('another uploader is running; exiting'); raise SystemExit(0)

def fold(v):
    v=(v or '').translate(str.maketrans({'’':"'",'‘':"'",'–':'-','—':'-','…':'...'}))
    return unicodedata.normalize('NFKD',v).encode('ascii','ignore').decode().strip()

def load_cookies():
    p=Path.home()/'.hermes/skills/productivity/pustaka-taratsa-upload/cookies.env'; d={}
    for line in p.read_text().splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k,v=line.split('=',1);d[k.strip()]=v.strip()
    return d

def session():
    s=requests.Session();s.headers['User-Agent']=UA;c=load_cookies()
    for k,v in c.items():
        s.cookies.set(k,v,domain='.taratsa.id');s.cookies.set(k,v,domain='pustaka.taratsa.id')
    return s

def check(s,title):
    r=s.get(BASE+'/api/webhook/check',params={'title':title,'format':'pdf'},timeout=60)
    if r.status_code!=200: raise RuntimeError(f'check HTTP {r.status_code}: {r.text[:200]}')
    return r.json()

def exact_pdf(d):
    for x in d.get('results',[]) or []:
        fm=[str(f).lower() for f in (x.get('formats') or [])]
        if x.get('exact_match') and (x.get('has_format') is True or 'pdf' in fm): return x
    return None

def upload(s,path):
    with path.open('rb') as f:
        r=s.post(BASE+'/api/webhook/upload',files={'file':(path.name,f,'application/pdf')},timeout=900)
    try: b=r.json()
    except: b={'text':r.text[:300]}
    return r.status_code,b

def verify(s,bid):
    r=s.get(f'{BASE}/read/{bid}/pdf',timeout=120,stream=True);r.close();return r.status_code

def main():
    import argparse
    ap=argparse.ArgumentParser()
    ap.add_argument('--limit',type=int,default=0)
    ap.add_argument('--sleep',type=float,default=3.0)
    ap.add_argument('--dry-run',action='store_true')
    ap.add_argument('--compressed-only',action='store_true',help='upload only prepared rows produced by the compression step')
    ap.add_argument('--only',action='append',default=[],help='restrict queue to index_title substrings (repeatable); implies re-attempting rows already logged')
    a=ap.parse_args()
    rows={}
    for line in MAN.read_text().splitlines():
        x=json.loads(line)
        if x.get('status')=='prepared': rows[x['index_title']]=x
    done={}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            try:
                x=json.loads(line)
                if x.get('status') in ('uploaded','exists'):done[x['index_title']]=x
            except:pass
    queue=[x for k,x in rows.items() if k not in done]
    if a.only:
        # Explicit selection overrides the done-set so a re-titled file can be retried;
        # the per-file exact-title check still prevents a duplicate.
        queue=[x for x in rows.values() if any(t in x['index_title'] for t in a.only)]
    if a.compressed_only:
        queue=[x for x in queue if x.get('compress_dpi') is not None]
    if a.limit:queue=queue[:a.limit]
    print(f'prepared={len(rows)} done={len(done)} queue={len(queue)} dry_run={a.dry_run}',flush=True)
    s=session(); out=LOG.open('a',encoding='utf-8')
    for i,x in enumerate(queue,1):
        title=x['title']; path=Path(x['prepared_path'])
        rec={'index_title':x['index_title'],'title':title,'path':str(path),'sha256':x.get('sha256')}
        try:
            d=check(s,title); ex=exact_pdf(d)
            if ex:
                rec.update(status='exists',book_id=ex.get('book_id')); print(f'{i}/{len(queue)} EXISTS {title} /book/{ex.get("book_id")}',flush=True)
            elif a.dry_run:
                rec['status']='would_upload'; print(f'{i}/{len(queue)} WOULD {title}',flush=True)
            else:
                code,b=upload(s,path)
                bid=b.get('book_id') if isinstance(b,dict) else None
                if code!=200 or not bid: raise RuntimeError(f'upload HTTP {code} body={b}')
                vs=verify(s,int(bid)); rec.update(status='uploaded',book_id=bid,http=code,verify_http=vs)
                if vs not in (200,301): raise RuntimeError(f'format verification HTTP {vs}')
                print(f'{i}/{len(queue)} UPLOADED {title} /book/{bid} verify={vs}',flush=True)
            out.write(json.dumps(rec,ensure_ascii=False)+'\n');out.flush()
        except Exception as e:
            rec.update(status='failed',error=repr(e));out.write(json.dumps(rec,ensure_ascii=False)+'\n');out.flush();print(f'{i}/{len(queue)} FAILED {title}: {e}',flush=True)
            msg=str(e)
            # A locked SQLite database is transient: back off and keep the queue moving.
            # An auth failure is terminal: every later file would fail the same way.
            if 'database is locked' in msg:
                time.sleep(20); continue
            if 'HTTP 401' in msg or 'HTTP 403' in msg:
                print('session/auth failure; stopping batch',flush=True); break
            continue
        time.sleep(a.sleep)
    out.close();print('done',flush=True)
if __name__=='__main__':main()
