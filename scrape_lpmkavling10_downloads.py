#!/usr/bin/env python3
"""Resolve/download LPM Kavling10 public documents from permitted source routes.

Direct WordPress PDFs and AnyFlip are inventoried; Google Drive/Dropbox are
reported as held by robots policy and are not fetched by this script. AnyFlip
text is used for metadata/page count only; it is not converted into a PDF.
"""
from __future__ import annotations
import hashlib, json, re, time
from pathlib import Path
from urllib.parse import urlparse
import requests
from lxml import html

ROOT=Path(__file__).resolve().parent/'output/lpmkavling10'
MANIFEST=ROOT/'source_manifest_v2.json'; LOG=ROOT/'download_log.jsonl'; FILES=ROOT/'files'; FILES.mkdir(exist_ok=True)
UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
HEAD={'User-Agent':UA}


def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for c in iter(lambda:f.read(1<<20),b''):h.update(c)
 return h.hexdigest()

def anyflip_key(url):
 m=re.search(r'anyflip\.com/([^/]+)/([^/]+)',url)
 return '/'.join(m.groups()) if m else ''

def source_items():
 d=json.loads(MANIFEST.read_text()); out=[]; seen=set()
 for p in d['posts']:
  for u in p['source_urls']:
   kind=u['kind']; url=u['url']
   if kind not in {'anyflip','direct_pdf'}: continue
   if kind=='anyflip':
    key=anyflip_key(url)
    if not key or key in seen: continue
    seen.add(key); url=f'https://anyflip.com/{key}/basic'
   else:
    if url in seen: continue
    seen.add(url)
   out.append({'source_id':str(p['id']),'post_url':p['url'],'title':p['title'],'published':p['published'],'author':p['author'],'categories':p['categories'],'source_url':u['url'],'resolved_url':url,'kind':kind})
 return out

def main():
 old={}
 if LOG.exists():
  for l in LOG.read_text(errors='replace').splitlines():
   try:r=json.loads(l);old[r['source_url']]=r
   except:pass
 s=requests.Session();s.headers.update(HEAD); rows=[]
 for i,item in enumerate(source_items(),1):
  if item['source_url'] in old: rows.append(old[item['source_url']]); continue
  rec={**item,'ts':time.strftime('%Y-%m-%dT%H:%M:%S')}
  try:
   r=s.get(item['resolved_url'],timeout=90); rec.update(http=r.status_code,content_type=r.headers.get('content-type',''),bytes=len(r.content),final_url=r.url)
   if item['kind']=='direct_pdf':
    if r.status_code==200 and r.content.startswith(b'%PDF-'):
     name=f"{item['source_id']}-{Path(urlparse(item['source_url']).path).name}"
     p=FILES/name; p.write_bytes(r.content); rec.update(status='downloaded',file=str(p.relative_to(ROOT)),sha256=sha(p),bytes=len(r.content))
    else: rec.update(status='invalid_pdf',reason='not HTTP 200 PDF')
   else:
    body=r.text; title=' '.join(html.fromstring(body).xpath('//h1[1]//text()')).strip() if r.status_code==200 else ''
    pages=[]
    for x in re.findall(r'Pages:\\s*(.*?)Click to View',body,re.S): pages=re.findall(r'\b(\d+)\s*-?\s*(\d*)',x)
    nums=re.findall(r'\bPages:\s*.*?\b(\d+)\s*$',body,re.S)
    rec.update(status='anyflip_inventory',anyflip_title=' '.join(title.split()),anyflip_key=anyflip_key(item['source_url']),page_text_sha256=hashlib.sha256(body.encode()).hexdigest(),page_count_hint=(max([int(a) for a in re.findall(r'(?<!\d)(\d{1,4})(?!\d)',body[-2000:])] or [0])))
  except Exception as e: rec.update(status='error',error=repr(e))
  with LOG.open('a',encoding='utf8') as f:f.write(json.dumps(rec,ensure_ascii=False)+'\n')
  rows.append(rec);print(i,rec['status'],rec['title'][:70],flush=True);time.sleep(1)
 print(json.dumps({'items':len(rows),'status':{s:sum(1 for r in rows if r.get('status')==s) for s in sorted({r.get('status') for r in rows})}},ensure_ascii=False))
if __name__=='__main__':main()
