#!/usr/bin/env python3
"""LPEM FEB UI 'Economic Outlook' (Indonesian site only): list via WP REST, find file links."""
import json, re, time, html
from pathlib import Path
from urllib.parse import urlparse
import requests
UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
OUT=Path('output/lpem_economic_outlook'); OUT.mkdir(parents=True,exist_ok=True)
s=requests.Session(); s.headers['User-Agent']=UA
posts=[]; page=1
while True:
    r=s.get('https://lpem.org/wp-json/wp/v2/posts',params={'categories':5355,'per_page':50,'page':page,'orderby':'date','order':'desc'},timeout=60)
    if r.status_code==400: break
    r.raise_for_status(); batch=r.json(); posts+=batch
    tp=int(r.headers.get('X-WP-TotalPages',1)); print('page',page,len(batch),'total',r.headers.get('X-WP-Total'),flush=True)
    if page>=tp: break
    page+=1; time.sleep(1)
rows=[]
for p in posts:
    body=p['content']['rendered']
    links=sorted(set(re.findall(r'href=["\']([^"\']+)["\']',body)))
    files=[l for l in links if re.search(r'\.(pdf|epub|xlsx?|docx?|pptx?|zip)(\?|$)',l,re.I)]
    rows.append({'id':p['id'],'slug':p['slug'],'link':p['link'],'date':p['date'],'modified':p['modified'],
      'title':html.unescape(p['title']['rendered']),'author_id':p['author'],'categories':p['categories'],'tags':p['tags'],
      'featured_media':p['featured_media'],'excerpt':re.sub(r'<[^>]+>','',html.unescape(p['excerpt']['rendered'])).strip(),
      'body_chars':len(body),'file_links':files,'all_hosts':sorted({urlparse(l).netloc for l in links if l.startswith('http')}),
      'lang':p.get('lang'),'body':body})
(OUT/'posts.json').write_text(json.dumps(rows,ensure_ascii=False,indent=1))
print('posts',len(rows),'with file links',sum(1 for r in rows if r['file_links']))
for r in rows:
    print(r['id'],r['date'][:10],r['body_chars'],len(r['file_links']),r['title'][:90])
