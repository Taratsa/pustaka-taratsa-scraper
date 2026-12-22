#!/usr/bin/env python3
"""Two-connection, resumable downloader for the Wikisource Commons scans."""
from __future__ import annotations
import fcntl, hashlib, json, os, re, threading, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import requests

ROOT=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT=ROOT/'output/wikisource_indeks_terbitan_berkala'
INV=OUT/'inventory_enriched.jsonl'; PROBE=OUT/'file_probe.jsonl'; FILES=OUT/'files'; DL=OUT/'download_manifest.jsonl'
UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'

def slug(v): return re.sub(r'[^a-z0-9]+','-',v.lower()).strip('-')[:100]

def filename(row):
    ext=Path(row['original_url'].split('?',1)[0]).suffix.lower()
    return slug(row['index_title'])+'-'+hashlib.sha256(row['index_title'].encode()).hexdigest()[:10]+ext

def valid_magic(path, ext):
    with path.open('rb') as f: b=f.read(16)
    return b.startswith(b'%PDF-') if ext=='.pdf' else (b.startswith(b'AT&TFORM') or b.startswith(b'DJVU'))

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for c in iter(lambda:f.read(1024*1024),b''): h.update(c)
    return h.hexdigest()

def load_expected():
    expected={}
    if PROBE.exists():
        for line in PROBE.read_text(encoding='utf-8').splitlines():
            try:
                x=json.loads(line); typ=(x.get('content_type') or '').lower()
                if x.get('http')==200 and (typ.startswith('application/pdf') or typ.startswith('image/vnd.djvu')) and x.get('size'):
                    expected[x['index_title']]=int(x['size'])
            except Exception: pass
    return expected

def load_done():
    done={}
    if DL.exists():
        for line in DL.read_text(encoding='utf-8').splitlines():
            try:
                x=json.loads(line); p=Path(x.get('downloaded_path',''))
                if x.get('status')=='ok' and p.exists() and valid_magic(p,p.suffix.lower()): done[x['index_title']]=x
            except Exception: pass
    for row in ROWS:
        p=FILES/filename(row)
        if row['index_title'] not in done and p.exists() and valid_magic(p,p.suffix.lower()):
            done[row['index_title']]={'index_title':row['index_title'],'status':'ok','downloaded_path':str(p),'file_name':p.name,'bytes':p.stat().st_size,'sha256':digest(p)}
    return done

ROWS=[]; EXPECTED={}; LOG_LOCK=threading.Lock()

def fetch(row, delay):
    ext=Path(row['original_url'].split('?',1)[0]).suffix.lower(); name=filename(row)
    dest=FILES/name; part=dest.with_suffix(ext+'.part'); target=EXPECTED.get(row['index_title'])
    x=dict(row); x.update({'downloaded_path':str(dest),'file_name':name})
    try:
        if not dest.exists():
            for attempt in range(6):
                part_size=part.stat().st_size if part.exists() else 0
                if attempt: time.sleep(min(90, 5*attempt))
                elif delay: time.sleep(delay)
                headers={'User-Agent':UA}
                if part_size: headers['Range']=f'bytes={part_size}-'
                try:
                    resp=requests.get(row['original_url'],headers=headers,timeout=(30,900),stream=True,allow_redirects=True)
                    try:
                        if resp.status_code == 403 and part_size == 0:
                            resp.close()
                            resp=requests.get(row['original_url'],headers={'User-Agent':UA,'Range':'bytes=0-'},timeout=(30,900),stream=True,allow_redirects=True)
                        resp.raise_for_status()
                        mode='ab' if part_size and resp.status_code==206 else 'wb'
                        if mode=='wb': part_size=0
                        with part.open(mode) as fh:
                            for chunk in resp.iter_content(1024*1024):
                                if chunk: fh.write(chunk)
                    finally:
                        resp.close()
                except (requests.RequestException,OSError):
                    if attempt==5: raise
                    continue
                size=part.stat().st_size
                if not valid_magic(part,ext):
                    part.unlink(missing_ok=True)
                    if attempt==5: raise RuntimeError('bad file magic')
                    continue
                if target and size != target:
                    if attempt==5: raise RuntimeError(f'size {size} != expected {target}')
                    continue
                part.replace(dest); break
            else: raise RuntimeError('download did not complete')
        if target and dest.stat().st_size != target: raise RuntimeError(f'final size {dest.stat().st_size} != expected {target}')
        if not valid_magic(dest,ext): raise RuntimeError('final bad magic')
        x.update({'status':'ok','bytes':dest.stat().st_size,'sha256':digest(dest),'expected_bytes':target})
        return x
    except Exception as exc:
        part.unlink(missing_ok=True)
        x.update({'status':'failed','error':repr(exc)})
        return x

def main():
    import argparse
    ap=argparse.ArgumentParser(); ap.add_argument('--workers',type=int,default=2); ap.add_argument('--delay',type=float,default=2.0); ap.add_argument('--limit',type=int,default=0); a=ap.parse_args()
    FILES.mkdir(exist_ok=True)
    lock=open(OUT/'.download-parallel.lock','w')
    try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError: print('another downloader is running; exiting',flush=True); return
    global ROWS,EXPECTED
    ROWS=[json.loads(l) for l in INV.read_text(encoding='utf-8').splitlines() if l.strip()]
    EXPECTED=load_expected(); done=load_done(); queue=[r for r in ROWS if r.get('original_url') and r['index_title'] not in done]
    if a.limit: queue=queue[:a.limit]
    print(f'rows={len(ROWS)} done={len(done)} queue={len(queue)} workers={a.workers}',flush=True)
    with DL.open('a',encoding='utf-8') as log, ThreadPoolExecutor(max_workers=max(1,min(a.workers,2))) as pool:
        futures={pool.submit(fetch,row,a.delay):row for row in queue}
        for n,fut in enumerate(as_completed(futures),1):
            x=fut.result()
            with LOG_LOCK:
                log.write(json.dumps(x,ensure_ascii=False)+'\n'); log.flush()
            if x['status']=='ok': print(f'{n}/{len(queue)} OK {x["file_name"]} {x["bytes"]}',flush=True)
            else: print(f'{n}/{len(queue)} FAIL {x["title"]}: {x["error"]}',flush=True)
    print('done',flush=True)
if __name__=='__main__': main()
