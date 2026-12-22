#!/usr/bin/env python3
"""Probe candidate Gerwani sources without downloading full files.

Creates output/langka_gerwani/source_probes.jsonl. For PDFs, streams only the
first 8 KiB and uses Content-Length/content-type. For archive.org, reads the
metadata API (JSON) to list file candidates. For HTML, records status/type and
small body head. Does not download complete binaries.
"""
from __future__ import annotations
import json, re, time, urllib.parse, urllib.request, urllib.error
from pathlib import Path

ROOT=Path(__file__).parent; OUT=ROOT/'output'/'langka_gerwani'; UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
rows=[json.loads(l) for l in open(OUT/'source_manifest.jsonl',encoding='utf8') if json.loads(l)['fetch_class']=='candidate_review']
# fetch one URL once; duplicates retain all Langka ids in output
urls={r['source_url']:[] for r in rows}
for r in rows: urls[r['source_url']].append(r['id'])

def req(url, headers=None, timeout=40):
    h={'User-Agent':UA}; h.update(headers or {})
    return urllib.request.Request(url,headers=h)

def probe(url):
    p=urllib.parse.urlsplit(url); host=p.netloc.lower(); path=p.path.lower()
    # IA metadata is an API-like metadata endpoint, but the record route is open.
    if host=='archive.org':
        m=re.search(r'/details/([^/?#]+)',url)
        if m:
            api='https://archive.org/metadata/'+m.group(1)
            try:
                with urllib.request.urlopen(req(api),timeout=40) as r:
                    d=json.loads(r.read(2_000_000).decode('utf8','replace'))
                fs=[]
                for f in d.get('files',[]):
                    n=f.get('name','')
                    if n.lower().endswith(('.pdf','.epub','.djvu','.doc','.jpg','.jpeg','.zip')):
                        fs.append({'name':n,'size':f.get('size'),'format':f.get('format')})
                return {'status':200,'probe':'ia_metadata','title':d.get('metadata',{}).get('title'),'license':d.get('metadata',{}).get('licenseurl') or d.get('metadata',{}).get('rights'),'files':fs[:100]}
            except Exception as e:return {'probe':'ia_metadata','error':f'{type(e).__name__}: {e}'}
    # Direct PDF-ish path: HEAD, then a range GET if HEAD is unhelpful.
    if path.endswith('.pdf') or '/pdf' in path or host in {'vuir.vu.edu.au','www.indonesia1965.org','patwalsh.net','archivio.unita.news'}:
        try:
            with urllib.request.urlopen(req(url,{'Range':'bytes=0-8191'}),timeout=40) as r:
                b=r.read(8192)
                return {'status':r.status,'probe':'range','final_url':r.geturl(),'content_type':r.headers.get('content-type'),'length':r.headers.get('content-length'),'content_range':r.headers.get('content-range'),'magic':b[:8].decode('latin1','replace'),'bytes':len(b)}
        except Exception as e:return {'probe':'range','error':f'{type(e).__name__}: {e}'}
    try:
        with urllib.request.urlopen(req(url),timeout=40) as r:
            b=r.read(12000)
            return {'status':r.status,'probe':'html_head','final_url':r.geturl(),'content_type':r.headers.get('content-type'),'length':r.headers.get('content-length'),'head':b[:1000].decode('utf8','replace')}
    except Exception as e:return {'probe':'html_head','error':f'{type(e).__name__}: {e}'}

done=set()
if (OUT/'source_probes.jsonl').exists():
    for line in open(OUT/'source_probes.jsonl',encoding='utf8'):
        try: done.add(json.loads(line)['source_url'])
        except Exception: pass
pending=[u for u in sorted(urls) if u not in done]
mode='a' if done else 'w'
with open(OUT/'source_probes.jsonl',mode,encoding='utf8') as f:
    for i,u in enumerate(pending,1):
        x=probe(u); x.update({'source_url':u,'langka_ids':urls[u]})
        f.write(json.dumps(x,ensure_ascii=False)+'\n');f.flush();print(i,'/',len(pending),x.get('status'),u,flush=True);time.sleep(1.0)
print('already done',len(done),'new',len(pending),'total',len(done)+len(pending),flush=True)
