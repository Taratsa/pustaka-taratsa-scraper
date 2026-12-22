#!/usr/bin/env python3
"""Fast, resumable Wikisource scan downloader.

Uses magic/size validation at download time; page-count and metadata validation
happen in the preparation stage. This avoids repeatedly parsing large malformed
PDF xrefs while preserving atomic .part files and stable index-keyed names.
"""
from __future__ import annotations
import fcntl, hashlib, json, os, re, time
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

def main():
    import argparse
    ap=argparse.ArgumentParser(); ap.add_argument('--delay',type=float,default=1.5); ap.add_argument('--limit',type=int,default=0); a=ap.parse_args()
    FILES.mkdir(exist_ok=True)
    lock=open(OUT/'.download-fast.lock','w')
    try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        print('another downloader is running; exiting',flush=True); return
    rows=[json.loads(l) for l in INV.read_text(encoding='utf-8').splitlines() if l.strip()]
    expected={}
    if PROBE.exists():
        for l in PROBE.read_text(encoding='utf-8').splitlines():
            try:
                x=json.loads(l); typ=(x.get('content_type') or '').lower()
                if x.get('http')==200 and (typ.startswith('application/pdf') or typ.startswith('image/vnd.djvu')) and x.get('size'):
                    expected[x['index_title']]=int(x['size'])
            except Exception: pass
    done={}
    if DL.exists():
        for l in DL.read_text(encoding='utf-8').splitlines():
            try:
                x=json.loads(l)
                if x.get('status')=='ok' and Path(x.get('downloaded_path','')).exists() and valid_magic(Path(x['downloaded_path']),Path(x['downloaded_path']).suffix.lower()):
                    done[x['index_title']]=x
            except Exception: pass
    # Existing valid destinations also count, even if an interrupted process
    # died after rename and before appending its ledger row.
    for r in rows:
        p=FILES/filename(r)
        if r['index_title'] not in done and p.exists() and valid_magic(p,p.suffix.lower()):
            done[r['index_title']]={'index_title':r['index_title'],'status':'ok','downloaded_path':str(p),'file_name':p.name,'bytes':p.stat().st_size,'sha256':digest(p)}
    queue=[r for r in rows if r.get('original_url') and r['index_title'] not in done]
    queue=queue[:a.limit or None]
    print(f'rows={len(rows)} done={len(done)} queue={len(queue)}',flush=True)
    s=requests.Session(); s.headers['User-Agent']=UA
    with DL.open('a',encoding='utf-8') as log:
        for i,r in enumerate(queue,1):
            ext=Path(r['original_url'].split('?',1)[0]).suffix.lower(); name=filename(r); dest=FILES/name; part=dest.with_suffix(ext+'.part'); x=dict(r); x.update({'downloaded_path':str(dest),'file_name':name})
            try:
                target=expected.get(r['index_title'])
                success=False
                for attempt in range(5):
                    start=part.stat().st_size if part.exists() else 0
                    headers={'Range':f'bytes={start}-'} if start else {}
                    if attempt: time.sleep(min(60,5*attempt))
                    try:
                        resp=s.get(r['original_url'],headers=headers,timeout=(30,900),stream=True,allow_redirects=True)
                        resp.raise_for_status()
                        mode='ab' if start and resp.status_code==206 else 'wb'
                        if start and resp.status_code==200:
                            start=0
                        with part.open(mode) as f:
                            for c in resp.iter_content(1024*1024):
                                if c: f.write(c)
                        resp.close()
                    except (requests.RequestException, OSError) as exc:
                        if attempt==4: raise
                        continue
                    size=part.stat().st_size
                    if not valid_magic(part,ext):
                        part.unlink(missing_ok=True)
                        if attempt==4: raise RuntimeError('bad file magic')
                        continue
                    if target and size != target:
                        # A short transfer is resumable; don't accept it.
                        if attempt==4: raise RuntimeError(f'size {size} != expected {target}')
                        continue
                    part.replace(dest); success=True; break
                if not success: raise RuntimeError('download did not complete')
                x.update({'status':'ok','bytes':dest.stat().st_size,'sha256':digest(dest),'expected_bytes':target})
                log.write(json.dumps(x,ensure_ascii=False)+'\n'); log.flush(); print(f'{i}/{len(queue)} OK {name} {x["bytes"]}',flush=True)
            except Exception as exc:
                part.unlink(missing_ok=True)
                x.update({'status':'failed','error':repr(exc)}); log.write(json.dumps(x,ensure_ascii=False)+'\n'); log.flush(); print(f'{i}/{len(queue)} FAIL {r["title"]}: {exc}',flush=True)
            time.sleep(a.delay)
    print('done',flush=True)
if __name__=='__main__': main()
