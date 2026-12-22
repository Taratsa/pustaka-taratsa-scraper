#!/usr/bin/env python3
"""Download permitted direct-PDF Gerwani sources, resumably and verified.

This stage only touches source URLs that are direct PDF routes on hosts whose
robots policy allowed the path. It does not use Delpher, Trove rendition,
Papers Past, or other held routes. Multiple Langka rows sharing one source URL
produce one local source file and one manifest row.
"""
from __future__ import annotations
import hashlib, json, re, time, urllib.parse
from collections import Counter
from pathlib import Path
import requests

ROOT=Path(__file__).parent; OUT=ROOT/'output'/'langka_gerwani'; FILES=OUT/'files'; FILES.mkdir(parents=True,exist_ok=True)
UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
ALLOWED_HOSTS={'archive.org','vuir.vu.edu.au','www.marxists.org','www.indonesia1965.org','patwalsh.net','archivio.unita.news'}
rows=[]
for line in open(OUT/'source_manifest.jsonl',encoding='utf8'):
    r=json.loads(line)
    if r.get('fetch_class')!='candidate_review': continue
    u=r.get('source_url') or ''; p=urllib.parse.urlsplit(u); h=p.netloc.lower()
    if h not in ALLOWED_HOSTS or not p.path.lower().endswith('.pdf'): continue
    rows.append(r)
by={}
for r in rows: by.setdefault(r['source_url'],[]).append(r)

def primary(rs):
    # Prefer a whole issue/work record to an article-snippet row sharing its PDF.
    return sorted(rs,key=lambda r:(0 if (r.get('kv') or {}).get('Jenis')!='Artikel' else 1, len((r.get('ld') or {}).get('name',''))))[0]

def slug(u):
    p=urllib.parse.urlsplit(u); n=Path(urllib.parse.unquote(p.path)).name or 'source.pdf'
    n=re.sub(r'[^A-Za-z0-9._-]+','_',n)
    if not n.lower().endswith('.pdf'): n += '.pdf'
    return hashlib.sha1(u.encode()).hexdigest()[:10]+'_'+n

def download(u,path):
    h=urllib.parse.urlsplit(u).netloc.lower(); tries=3; last=None
    for attempt in range(tries):
        part=path.with_suffix(path.suffix+'.part')
        try:
            with requests.get(u,headers={'User-Agent':UA},stream=True,timeout=(30,180),allow_redirects=True) as r:
                r.raise_for_status()
                ct=(r.headers.get('content-type') or '').lower()
                with open(part,'wb') as f:
                    first=b''; total=0
                    for chunk in r.iter_content(1024*1024):
                        if not chunk: continue
                        if not first: first=chunk[:16]
                        f.write(chunk); total+=len(chunk)
                if not first.startswith(b'%PDF-'):
                    part.unlink(missing_ok=True); raise ValueError(f'not PDF magic: {ct} {first[:12]!r}')
                part.replace(path)
                return {'status':r.status_code,'bytes':total,'content_type':ct,'final_url':r.url}
        except Exception as e:
            last=e; part.unlink(missing_ok=True); time.sleep(4*(attempt+1))
    raise last

out=[]
for i,(u,rs) in enumerate(sorted(by.items()),1):
    a=primary(rs); path=FILES/slug(u); rec={'source_url':u,'langka_ids':[r['id'] for r in rs], 'title':(a.get('ld') or {}).get('name') or a['id'], 'author':(a.get('ld') or {}).get('author'), 'publisher':(a.get('kv') or {}).get('Terbitan') or '', 'date':(a.get('ld') or {}).get('datePublished') or '', 'source_host':urllib.parse.urlsplit(u).netloc.lower(),'file':str(path),'status':'pending'}
    try:
        if path.exists() and path.stat().st_size>0:
            data=path.read_bytes()[:8]
            if not data.startswith(b'%PDF-'): path.unlink()
        if not path.exists(): meta=download(u,path)
        else: meta={'status':'existing','bytes':path.stat().st_size,'content_type':'application/pdf','final_url':u}
        import pypdf
        reader=pypdf.PdfReader(str(path),strict=False)
        rec.update(meta,status='downloaded',pages=len(reader.pages),sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    except Exception as e:
        rec.update(status='failed',error=f'{type(e).__name__}: {e}')
    out.append(rec); print(i,'/',len(by),rec['status'],rec['source_host'],rec['title'][:90],flush=True)
    time.sleep(1.0 if rec['source_host']=='www.marxists.org' else .5)
with open(OUT/'direct_pdf_downloads.jsonl','w',encoding='utf8') as f:
    for r in out:f.write(json.dumps(r,ensure_ascii=False)+'\n')
print('summary',Counter(r['status'] for r in out),'urls',len(out),'records',sum(len(r['langka_ids']) for r in out),flush=True)
