#!/usr/bin/env python3
"""Probe Wikisource/Commons original scan URLs before downloading."""
from __future__ import annotations
import json, time
from pathlib import Path
import requests

ROOT=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT=ROOT/'output/wikisource_indeks_terbitan_berkala'
INV=OUT/'inventory.jsonl'; PROBE=OUT/'file_probe.jsonl'
UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'

rows=[json.loads(l) for l in INV.read_text(encoding='utf-8').splitlines() if l.strip()]
done={}
if PROBE.exists():
    for l in PROBE.read_text(encoding='utf-8').splitlines():
        try:
            x=json.loads(l)
            # Only a confirmed PDF/DjVu HEAD is final. 429/5xx and HTML
            # responses remain retryable and must not poison the done-set.
            typ=(x.get('content_type') or x.get('fallback_type') or '').lower()
            good=x.get('http') == 200 and (typ.startswith('application/pdf') or typ.startswith('image/vnd.djvu')) and int(x.get('size') or x.get('fallback_size') or 0)>0
            if good: done[x.get('index_title','')]=x
        except json.JSONDecodeError: pass
queue=[r for r in rows if r.get('original_url') and r.get('index_title') not in done]
print(f'inventory={len(rows)} confirmed={len(done)} retry_queue={len(queue)}',flush=True)
s=requests.Session(); s.headers['User-Agent']=UA
with PROBE.open('a',encoding='utf-8') as out:
    for i,row in enumerate(queue,1):
        u=row['original_url']; x={'index_title':row['index_title'],'original_url':u}
        try:
            time.sleep(10.0)
            r=s.head(u,timeout=60,allow_redirects=True)
            x.update({'http':r.status_code,'final_url':r.url,'content_type':r.headers.get('Content-Type',''),'size':int(r.headers.get('Content-Length','0') or 0),'accept_ranges':r.headers.get('Accept-Ranges','')})
            if r.status_code==429:
                wait=int(r.headers.get('Retry-After','60') or '60'); print(f'429: backing off {wait}s',flush=True); time.sleep(wait)
                # Do not append a final-looking HTML response; retry this item
                # on the next invocation rather than hammering it now.
            elif r.status_code in (405,403) or not x['size']:
                time.sleep(1.0)
                q=s.get(u,headers={'Range':'bytes=0-0'},timeout=60,stream=True,allow_redirects=True)
                x.update({'fallback_http':q.status_code,'fallback_final_url':q.url,'fallback_type':q.headers.get('Content-Type',''),'fallback_size':int(q.headers.get('Content-Length','0') or 0),'content_range':q.headers.get('Content-Range','')})
                q.close()
        except Exception as e:
            x['error']=repr(e)
        out.write(json.dumps(x,ensure_ascii=False)+'\n'); out.flush()
        typ=(x.get('content_type') or x.get('fallback_type') or '').lower()
        good=x.get('http') == 200 and (typ.startswith('application/pdf') or typ.startswith('image/vnd.djvu')) and int(x.get('size') or x.get('fallback_size') or 0)>0
        if good: done[x['index_title']]=x
        print(f'{i}/{len(queue)} {row["title"][:54]} | {x.get("http")} | {x.get("size",0)} | {x.get("content_type","")[:25]} | {x.get("error","")}',flush=True)

allx=list(done.values())
total=sum(int(x.get('size') or x.get('fallback_size') or 0) for x in allx)
from collections import Counter
print('SUMMARY',json.dumps({'confirmed':len(allx),'total_bytes':total,'total_gib':round(total/1024**3,2),'http':Counter(str(x.get('http')) for x in allx),'types':Counter(x.get('content_type','') for x in allx)},default=str),flush=True)
json.dump({'confirmed':len(allx),'total_bytes':total,'total_gib':round(total/1024**3,2)},(OUT/'file_probe_summary.json').open('w'),indent=2)
