#!/usr/bin/env python3
"""Hash-verify every uploaded Bambang Khusen PDF against Taratsa's file route."""
from __future__ import annotations
import hashlib, importlib.util, json, time
from pathlib import Path
ROOT=Path(__file__).resolve().parent
OUT=ROOT/'output/bambangkhusen'
spec=importlib.util.spec_from_file_location('u', ROOT/'upload_kaoem.py')
u=importlib.util.module_from_spec(spec); assert spec and spec.loader; spec.loader.exec_module(u)
s=u.make_session()
rows=[json.loads(x) for x in (OUT/'upload_manifest.jsonl').read_text().splitlines() if x.strip()]
out=[]
for n,row in enumerate(rows,1):
    p=Path(row['path']); bid=int(row['book_id'])
    local_sha=hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
    rec={'n':n,'file':row['file'],'book_id':bid,'path':str(p),'local_exists':p.exists(),'local_sha256':local_sha}
    try:
        r=None
        for attempt in range(4):
            r=s.get(f'{u.BASE}/show/{bid}/pdf',stream=True,timeout=300)
            if r.status_code==200: break
            r.close(); time.sleep(10*(attempt+1))
        rec['http']=r.status_code
        rec['content_type']=r.headers.get('content-type')
        rec['content_length_header']=r.headers.get('content-length')
        h=hashlib.sha256(); size=0; magic=b''
        if r.status_code==200:
            for chunk in r.iter_content(1<<20):
                if not magic: magic=chunk[:5]
                h.update(chunk); size+=len(chunk)
        r.close()
        rec.update(server_bytes=size,server_sha256=h.hexdigest(),magic_ok=magic==b'%PDF-',length_ok=(not rec['content_length_header'] or int(rec['content_length_header'])==size),sha_equal=(local_sha is not None and h.hexdigest()==local_sha))
        rec['status']='ok' if rec['http']==200 and rec['magic_ok'] and rec['length_ok'] and rec['sha_equal'] else 'failed'
    except Exception as e:
        rec.update(status='error',error=repr(e))
    out.append(rec)
    print(n,rec['status'],bid,row['title'][:75],flush=True)
    time.sleep(.45)
(OUT/'hash_verify.json').write_text(json.dumps(out,ensure_ascii=False,indent=1))
from collections import Counter
print('SUMMARY',Counter(x['status'] for x in out),'sha_equal',sum(x.get('sha_equal',False) for x in out),'of',len(out))
for x in out:
    if x['status']!='ok': print('FAIL',x)
