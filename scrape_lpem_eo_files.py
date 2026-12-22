#!/usr/bin/env python3
import json, re, time, html, urllib.parse
from pathlib import Path
import requests
UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
OUT=Path('output/lpem_economic_outlook'); FE=OUT/'frontend'; FE.mkdir(exist_ok=True)
rows=json.load(open(OUT/'posts.json')); btn={b['id']:b['buttons'] for b in json.load(open(OUT/'buttons.json'))}
s=requests.Session(); s.headers['User-Agent']=UA
res=[]
for i,r in enumerate(rows,1):
    f=FE/f"{r['id']}.html"
    if not f.exists():
        x=s.get(r['link'],timeout=60); assert x.status_code==200,(r['id'],x.status_code)
        f.write_text(x.text); time.sleep(1)
    t=f.read_text()
    files=[]
    for m in re.finditer(r'viewer\.php\?file=([^&"\s]+)(?:&#038;|&amp;|&)attachment_id=(\d+)',t):
        u=urllib.parse.unquote(html.unescape(m.group(1)))
        if u not in [x['url'] for x in files]: files.append({'url':u,'attachment_id':int(m.group(2)),'via':'pdfjs'})
    for m in re.finditer(r'href="([^"]*sdm_process_download[^"]*)"[^>]*title="([^"]*)"',t):
        files.append({'url':html.unescape(m.group(1)),'title_attr':m.group(2),'via':'sdm'})
    og=lambda k:(re.search(r'<meta property="%s" content="([^"]*)"'%k,t) or [None,None])[1]
    res.append({**{k:r[k] for k in ('id','link','date','title','slug')},'og_title':og('og:title'),
                'published':og('article:published_time'),'modified':og('article:modified_time'),'files':files})
    print(i,r['id'],len(files),[x['url'].rsplit('/',1)[-1][:40] if x['via']=='pdfjs' else x.get('title_attr') for x in files],flush=True)
json.dump(res,open(OUT/'files.json','w'),ensure_ascii=False,indent=1)
