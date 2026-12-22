#!/usr/bin/env python3
"""Final live verification for the Bambang Khusen PDF batch."""
from __future__ import annotations
import hashlib, html, json, re, time
from pathlib import Path
import requests
ROOT=Path(__file__).resolve().parent; OUT=ROOT/'output/bambangkhusen'; BASE='https://pustaka.taratsa.id'
UA='Hermes-Upload/1.0'
def load_cookies():
 p=Path.home()/'.hermes/skills/productivity/pustaka-taratsa-upload/cookies.env'; d={}
 for line in p.read_text().splitlines():
  if '=' in line and not line.lstrip().startswith('#'):
   k,v=line.split('=',1); d[k.strip()]=v.strip()
 return d
s=requests.Session(); s.headers['User-Agent']=UA
for k,v in load_cookies().items(): s.cookies.set(k,v,domain='.taratsa.id'); s.cookies.set(k,v,domain='pustaka.taratsa.id')
rows=[]
for n,rec in enumerate([json.loads(x) for x in (OUT/'upload_manifest.jsonl').read_text().splitlines() if x.strip()],1):
 bid=rec.get('book_id'); title=rec['title']; out={**rec,'final_index':n,'book_id':bid}
 try:
  ck=s.get(BASE+'/api/webhook/check',params={'title':title,'format':'pdf'},timeout=60)
  out['check_http']=ck.status_code
  data=ck.json() if ck.status_code==200 else {}
  matches=[x for x in data.get('results',[]) or [] if x.get('exact_match') and 'pdf' in {str(f).lower() for f in (x.get('formats') or [])}]
  out['exact_matches']=[{'book_id':x.get('book_id'),'title':x.get('title'),'formats':x.get('formats')} for x in matches]
  out['exact_live']=any(str(x.get('book_id'))==str(bid) for x in matches)
  rd=s.get(f'{BASE}/read/{bid}/pdf',timeout=120,stream=True); out['read_http']=rd.status_code; rd.close()
  pg=s.get(f'{BASE}/book/{bid}/',timeout=60,allow_redirects=True); out['page_http']=pg.status_code; out['page_url']=pg.url
  pg.encoding='utf-8'; t=pg.text
  def one(pattern):
   m=re.search(pattern,t,re.S); return html.unescape(m.group(1)).strip() if m else ''
  authors=[html.unescape(x).strip() for x in re.findall(r'property="book:author"\s+content="([^"]*)"',t)]
  out.update(page_title=one(r'property="og:title"\s+content="([^"]*)"'),page_author=authors,page_publisher=one(r'property="book:publisher"\s+content="([^"]*)"'),page_date=one(r'property="book:release_date"\s+content="([^"]*)"'),page_locale=one(r'property="og:locale"\s+content="([^"]*)"'))
  out['page_title_ok']=out['page_title'].replace(' | Pustaka Taratsa','').strip()==title
  out['echo']=rec.get('echo',{})
 except Exception as e:
  out['error']=repr(e)
 rows.append(out); print(n,bid,'OK' if out.get('exact_live') and out.get('read_http')==200 and out.get('page_http')==200 else 'CHECK',title[:75],flush=True); time.sleep(.45)
(OUT/'final_verify.json').write_text(json.dumps(rows,ensure_ascii=False,indent=1))
print('TOTAL',len(rows),'exact_live',sum(bool(x.get('exact_live')) for x in rows),'read200',sum(x.get('read_http')==200 for x in rows),'page200',sum(x.get('page_http')==200 for x in rows),'title_ok',sum(bool(x.get('page_title_ok')) for x in rows),'errors',sum('error' in x for x in rows))
for x in rows:
 if not (x.get('exact_live') and x.get('read_http')==200 and x.get('page_http')==200 and x.get('page_title_ok')): print('FAIL',x.get('book_id'),x.get('title'),x.get('error'),x.get('exact_matches'),x.get('read_http'),x.get('page_http'),x.get('page_title'))
