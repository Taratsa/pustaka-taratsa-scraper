#!/usr/bin/env python3
"""Run exact title+PDF duplicate checks for candidate Gerwani records.

No upload, no source fetch. Query is intentionally title + format only: related
matches are retained as related, not treated as duplicates.
"""
import json, time, importlib.util, requests
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).parent; OUT=ROOT/'output'/'langka_gerwani'
spec=importlib.util.spec_from_file_location('u','/home/xx/data/apps/marxists-upload/upload_marxists.py');u=importlib.util.module_from_spec(spec);spec.loader.exec_module(u)
s=requests.Session();s.headers['User-Agent']='Hermes-Upload/1.0'
for k in ('cf_clearance','session','remember_token'):
    s.cookies.set(k,u.ENV[k],domain='.taratsa.id')
    if k!='cf_clearance': s.cookies.set(k,u.ENV[k],domain='pustaka.taratsa.id')
B='https://pustaka.taratsa.id'
rows=[]
for l in open(OUT/'source_manifest.jsonl',encoding='utf8'):
    r=json.loads(l)
    if r['fetch_class']=='candidate_review': rows.append(r)
# dedupe identical source URLs only for checking; retain all source ids in row.
by={}
for r in rows: by.setdefault(r['source_url'],[]).append(r)
out=[]
for n,(url,rs) in enumerate(by.items(),1):
    title=(rs[0].get('ld') or {}).get('name') or rs[0].get('id')
    result={'source_url':url,'langka_ids':[r['id'] for r in rs],'title':title}
    try:
        q=s.get(B+'/api/webhook/check',params={'title':title,'format':'pdf'},timeout=90)
        result['http_status']=q.status_code
        if q.status_code==200:
            d=q.json(); result['count']=d.get('count'); result['results']=d.get('results',[])
            exact=[x for x in d.get('results',[]) if x.get('exact_match')]
            result['classification']='exact_duplicate' if exact and any(x.get('has_format') is True or 'pdf' in [str(f).lower() for f in (x.get('formats') or [])] for x in exact) else ('related_or_missing_format' if d.get('results') else 'no_exact_match')
        else: result['classification']='check_transient'
    except Exception as e: result['classification']='check_error';result['error']=f'{type(e).__name__}: {e}'
    out.append(result)
    if n%25==0: print(n,'/',len(by),Counter(x['classification'] for x in out),flush=True)
    time.sleep(.45)
with open(OUT/'dedupe_candidate_urls.jsonl','w',encoding='utf8') as f:
    for r in out:f.write(json.dumps(r,ensure_ascii=False)+'\n')
print('checked urls',len(out),'records',len(rows),Counter(x['classification'] for x in out),flush=True)
