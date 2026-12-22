#!/usr/bin/env python3
from __future__ import annotations
import html, json, os, re, time, zipfile, io, sys
from pathlib import Path
import requests

ROOT=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT=ROOT/'output'/'anarchist_latest_check'
OUT.mkdir(parents=True,exist_ok=True)
SRC='https://id.anarchistlibraries.net'
SOURCE_UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
TARATSA='https://pustaka.taratsa.id'
TARATSA_UA='Hermes-Upload/1.0'

def strip(x):
    x=re.sub(r'<br\s*/?>',' ',x,flags=re.I)
    x=re.sub(r'<[^>]+>',' ',x)
    return re.sub(r'\s+',' ',html.unescape(x)).strip()

def block(t,id_):
    m=re.search(r'<div id="%s">(.*?)</div>'%re.escape(id_),t,re.S)
    if not m:return ''
    return re.sub(r'<span[^>]*id="[^"]*-label"[^>]*>.*?</span>','',m.group(1),flags=re.S)

def anchors(b):
    return ', '.join(x for x in (strip(a) for a in re.findall(r'<a[^>]*>(.*?)</a>',b,re.S)) if x)

def parse_detail(slug,t):
    m=re.search(r'<div id="texttitle">(.*?)</div>',t,re.S)
    if not m:m=re.search(r'<h1[^>]*id="text-title"[^>]*>(.*?)</h1>',t,re.S)
    title=strip(m.group(1)) if m else ''
    title=re.sub(r'^Title:\s*','',title)
    src=block(t,'preamblesrc')
    sm=re.search(r'<a[^>]*href="([^"]+)"',src)
    pd=re.search(r'<div id="publicationdates">(.*?)</div>',t,re.S)
    pubdate=strip(re.sub(r'<span[^>]*id="[^-"]*-label"[^>]*>.*?</span>','',pd.group(1),flags=re.S)) if pd else ''
    lang=anchors(block(t,'languages'))
    return {
      'slug':slug,'title':title,'authors':anchors(block(t,'authors')),
      'publisher':anchors(block(t,'publications')),'language':lang,
      'topics':anchors(block(t,'topics')),'pubdate':pubdate,
      'source_url':sm.group(1) if sm else '',
      'source_note':strip(re.sub(r'<a[^>]*>.*?</a>','',src,flags=re.S)),
      'rights_text': ' '.join(strip(x) for x in re.findall(r'.{0,100}(?:licen[cs]|hak cipta|copyright|copyleft|public domain|creative commons).{0,200}',t,re.I|re.S)),
    }

def slug_from(u):
    m=re.search(r'/library/([^/?#\s]+)',u)
    return m.group(1) if m else None

def main():
    src=requests.Session();src.headers['User-Agent']=SOURCE_UA
    r=src.get(SRC+'/latest?bare=1',timeout=120);r.raise_for_status()
    latest=[]
    for href,body in re.findall(r'<a[^>]+href="([^"]*/library/[^"]+)"[^>]*>(.*?)</a>',r.text,re.S|re.I):
        s=slug_from(href)
        if s and s not in {x['slug'] for x in latest}:
            label=strip(body)
            latest.append({'slug':s,'url':href,'label':label})
    latest=latest[:10]
    print('latest_count',len(latest))
    rows=[]
    for i,x in enumerate(latest,1):
        durl=f"{SRC}/library/{x['slug']}"
        dr=src.get(durl,timeout=120)
        row=parse_detail(x['slug'],dr.text) if dr.status_code==200 else {'slug':x['slug'],'title':'','authors':'','publisher':'','language':'','topics':'','pubdate':'','source_url':'','source_note':'','rights_text':''}
        row.update({'listing_label':x['label'],'detail_http':dr.status_code,'detail_url':durl,'epub_url':f"{SRC}/library/{x['slug']}.epub"})
        er=src.get(row['epub_url'],timeout=180)
        row['epub_http']=er.status_code;row['epub_bytes']=len(er.content);row['epub_content_type']=er.headers.get('content-type','')
        row['epub_valid']=False;row['epub_opf']={};row['epub_error']=''
        if er.status_code==200 and er.content[:2]==b'PK':
            try:
                z=zipfile.ZipFile(io.BytesIO(er.content)); bad=z.testzip(); row['epub_valid']=bad is None
                cont=z.read('META-INF/container.xml').decode('utf-8','replace')
                opf_path=re.search(r'full-path="([^"]+\.opf)"',cont).group(1)
                opf=z.read(opf_path).decode('utf-8','replace')
                for tag in ('title','creator','publisher','date','language','source'):
                    vals=re.findall(r'<dc:%s\b[^>]*>(.*?)</dc:%s>'%(tag,tag),opf,re.S|re.I)
                    row['epub_opf'][tag]=[strip(v) for v in vals]
                row['epub_names']=len(z.namelist());row['epub_zip_bad']=bad
            except Exception as e: row['epub_error']=repr(e)
        ts=requests.Session();ts.headers['User-Agent']=TARATSA_UA
        # cookies from upload helper, no values printed
        sys.path.insert(0,str(ROOT))
        from upload_sea import load_cookies
        for n,v in load_cookies().items():
            ts.cookies.set(n,v,domain='.taratsa.id');ts.cookies.set(n,v,domain='pustaka.taratsa.id')
        q=ts.get(TARATSA+'/api/webhook/check',params={'title':row['title'],'format':'epub'},timeout=60)
        row['taratsa_check_http']=q.status_code
        try:
            jd=q.json();res=jd.get('results',[])
            exact=[a for a in res if a.get('exact_match')]
            row['taratsa_exact_epub']=[{k:a.get(k) for k in ('book_id','title','formats','has_format','exact_match')} for a in exact if a.get('has_format') or 'EPUB' in [str(f).upper() for f in (a.get('formats') or [])]]
            row['taratsa_related']=[{k:a.get(k) for k in ('book_id','title','formats','exact_match')} for a in res[:5]]
        except Exception as e:row['taratsa_error']=repr(e)
        rows.append(row)
        print(f"{i}/10 {row['title']} | {row['language']} | detail={row['detail_http']} epub={row['epub_http']} {row['epub_bytes']}B valid={row['epub_valid']} exact_epub={len(row.get('taratsa_exact_epub',[]))}",flush=True)
        time.sleep(1.0)
    json.dump(rows,open(OUT/'report.json','w'),ensure_ascii=False,indent=2)
    print('saved',OUT/'report.json')
    print('epub_valid',sum(bool(x.get('epub_valid')) for x in rows),'of',len(rows))
    print('exact_epub',sum(bool(x.get('taratsa_exact_epub')) for x in rows),'of',len(rows))
if __name__=='__main__':main()
