#!/usr/bin/env python3
"""Fetch LPM Kavling 10 detail pages and inventory outbound PDF links."""
from __future__ import annotations
import hashlib, json, re, time
from pathlib import Path
from urllib.parse import urljoin, urlparse
import requests
from lxml import html

ROOT=Path(__file__).resolve().parent/'output/lpmkavling10'; ROOT.mkdir(parents=True,exist_ok=True)
BASE='https://lpmkavling10.com'; UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
HEAD={'User-Agent':UA}
SRC=ROOT/'category_manifest.json'; LOG=ROOT/'details.jsonl'
posts=json.load(open(SRC,encoding='utf8'))['posts']
done={}
if LOG.exists():
 for line in LOG.read_text(encoding='utf8').splitlines():
  if line.strip():
   x=json.loads(line); done[x['url']]=x
s=requests.Session(); s.headers.update(HEAD)

def clean(x): return ' '.join((x or '').split())
def meta(doc,name=None,prop=None):
 q=[]
 if name:q+=doc.xpath(f'//meta[@name="{name}"]/@content')
 if prop:q+=doc.xpath(f'//meta[@property="{prop}"]/@content')
 return clean(q[0]) if q else ''
def date_from(doc):
 vals=doc.xpath('//article[1]//time/@datetime | //article[1]//time/text()')
 return clean(vals[0]) if vals else ''

def process(row):
 r=s.get(row['url'],timeout=60); r.raise_for_status(); r.encoding='utf8'; doc=html.fromstring(r.text)
 article=doc.xpath('//article[1]')[0] if doc.xpath('//article[1]') else doc
 body=article.xpath('.//*[contains(concat(" ",normalize-space(@class)," ")," entry-content ")]')
 body=body[0] if body else article
 links=[]
 for a in body.xpath('.//a[@href]'):
  href=urljoin(row['url'],a.get('href')); text=clean(a.text_content())
  if '.pdf' in href.lower() or re.search(r'\b(pdf|download|unduh)\b',text,re.I):
   links.append({'url':href,'text':text})
 links2=[]
 for x in links:
  if x not in links2:links2.append(x)
 cats=[]
 for a in article.xpath('.//a[contains(@rel,"category") or contains(@href,"/category/")]'):
  t=clean(a.text_content())
  if t and t not in cats:cats.append(t)
 title=clean(article.xpath('string(.//h1[contains(@class,"entry-title") or contains(@class,"post-title")][1])')) or clean(doc.xpath('string(//h1[1])'))
 desc=meta(doc,'description') or meta(doc,prop='og:description')
 return {'url':row['url'],'listing_pages':row.get('listing_pages',[]),'http':r.status_code,'bytes':len(r.content),'title':title,'published':date_from(doc),'categories':cats,'description':desc,'links':links2,'host_counts':{h:sum(1 for x in links2 if urlparse(x['url']).netloc==h) for h in sorted({urlparse(x['url']).netloc for x in links2})},'sha256_html':hashlib.sha256(r.content).hexdigest()}

with LOG.open('a',encoding='utf8') as out:
 for n,row in enumerate(posts,1):
  if row['url'] in done: continue
  try:
   rec=process(row)
  except Exception as e:
   rec={'url':row['url'],'listing_pages':row.get('listing_pages',[]),'status':'error','error':repr(e)}
  out.write(json.dumps(rec,ensure_ascii=False)+'\n');out.flush()
  print(n,rec.get('status',rec.get('http')),len(rec.get('links',[])),rec.get('title','')[:90],flush=True)
  time.sleep(1)
print('done')
