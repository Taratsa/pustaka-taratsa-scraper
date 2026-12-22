#!/usr/bin/env python3
"""Download the PDFs linked from bambangkhusenalmarie.wordpress.com/unduh/ (robots-allowed, serial, resumable)."""
import json, hashlib, time, sys
from pathlib import Path
import requests
ROOT=Path(__file__).parent/'output/bambangkhusen'; FILES=ROOT/'files'; FILES.mkdir(parents=True,exist_ok=True)
UA={'User-Agent':'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'}
links=json.load(open(ROOT/'links.json'))
seen={};
for r in links: seen.setdefault(r['url'],r)
MAN=ROOT/'download_manifest.jsonl'
done={json.loads(l)['url'] for l in MAN.read_text().splitlines() if l.strip()} if MAN.exists() else set()
s=requests.Session(); s.headers.update(UA)
with MAN.open('a') as log:
    for n,(url,r) in enumerate(seen.items(),1):
        if url in done: continue
        name=url.rsplit('/',1)[1]; year_month='-'.join(url.split('/uploads/')[1].split('/')[:2])
        dst=FILES/f'{year_month}_{name}'; part=dst.with_suffix('.part')
        rec={'url':url,'anchor':r['anchor'],'li':r['li'],'path':str(dst)}
        try:
            for a in range(4):
                resp=s.get(url,stream=True,timeout=120)
                if resp.status_code in (429,503):
                    time.sleep(int(resp.headers.get('Retry-After',15))*(a+1)); continue
                break
            rec['http']=resp.status_code
            if resp.status_code==200:
                h=hashlib.sha256(); n_b=0
                with part.open('wb') as f:
                    for ch in resp.iter_content(1<<16): f.write(ch); h.update(ch); n_b+=len(ch)
                cl=resp.headers.get('Content-Length'); magic=part.read_bytes()[:5]
                rec.update(bytes=n_b,content_length=cl,content_type=resp.headers.get('content-type'),last_modified=resp.headers.get('last-modified'),sha256=h.hexdigest(),magic_ok=magic==b'%PDF-')
                if magic==b'%PDF-' and (cl is None or int(cl)==n_b): part.rename(dst); rec['status']='ok'
                else: rec['status']='invalid'
            else: rec['status']='http_error'
        except Exception as e: rec.update(status='error',error=repr(e))
        log.write(json.dumps(rec,ensure_ascii=False)+'\n'); log.flush()
        print(n,rec['status'],rec.get('bytes'),name,flush=True); time.sleep(1.5)
