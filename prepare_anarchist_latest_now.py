#!/usr/bin/env python3
from __future__ import annotations
import html,io,json,os,re,time,zipfile
from pathlib import Path
ROOT=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
IN=ROOT/'output'/'anarchist_latest_check'
OUT=IN/'prepared'
OUT.mkdir(parents=True,exist_ok=True)
LANG={'English':'en','Dutch':'nl','Spanish':'es','Indonesia':'id'}

def esc(s): return html.escape(s or '',quote=False)
def rewrite(opf,row):
    fields={
      'creator':f'<dc:creator opf:role="aut">{esc(row["authors"])}</dc:creator>',
      'title':f'<dc:title>{esc(row["title"])}</dc:title>',
      'date':f'<dc:date>{row["pubdate"]}-01-01</dc:date>',
      'language':f'<dc:language>{LANG.get(row["language"],"und")}</dc:language>',
      'publisher':f'<dc:publisher>{esc(row["publisher"])}</dc:publisher>',
      'subject':f'<dc:subject>{esc(row["topics"])}</dc:subject>',
      'source':f'<dc:source>{esc(row["source_url"])}</dc:source>',
      'description':f'<dc:description>Sumber: {esc(row["source_url"])}. Diambil dari Perpustakaan Anarkis: {esc(row["detail_url"])}</dc:description>',
    }
    m=re.search(r'</(?:opf:)?metadata>',opf,re.I)
    if not m: raise ValueError('metadata close missing')
    head,tail=opf[:m.start()],opf[m.start():]
    for tag in fields:
        head=re.sub(r'<dc:%s\b[^>]*>.*?</dc:%s>\s*'%(tag,tag),'',head,flags=re.S|re.I)
        head=re.sub(r'<dc:%s\b[^>]*/>\s*'%tag,'',head,flags=re.I)
    return head.rstrip()+'\n    '+'\n    '.join(fields.values())+'\n  '+tail

def repack(src,dst,opfname,new):
    with zipfile.ZipFile(io.BytesIO(src)) as z,zipfile.ZipFile(dst,'w') as o:
        names=z.namelist(); order=['mimetype']+[n for n in names if n!='mimetype']
        for n in order:
            b=z.read(n)
            if n==opfname:b=new.encode()
            if n=='mimetype':
                zi=zipfile.ZipInfo('mimetype');o.writestr(zi,b,zipfile.ZIP_STORED)
            else:o.writestr(n,b,zipfile.ZIP_DEFLATED)

def main():
    rows=json.load(open(IN/'report.json',encoding='utf-8'))
    bad=[]; manifest=[]
    for r in rows:
        try:
            raw=__import__('requests').get(r['epub_url'],headers={'User-Agent':'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'},timeout=180).content
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                opf=next(n for n in z.namelist() if n.endswith('.opf'))
                old=z.read(opf).decode('utf-8','replace')
            new=rewrite(old,r)
            dst=OUT/(r['slug']+'.epub');repack(raw,dst,opf,new)
            with zipfile.ZipFile(dst) as z:
                assert z.namelist()[0]=='mimetype' and z.infolist()[0].compress_type==zipfile.ZIP_STORED
                assert z.testzip() is None
                check=z.read(opf).decode()
                for val in (r['title'],r['authors'],r['publisher'],r['pubdate']+'-01-01',LANG.get(r['language'],'und')): assert val in check,(r['slug'],val)
            manifest.append({'slug':r['slug'],'title':r['title'],'author':r['authors'],'publisher':r['publisher'],'date':r['pubdate']+'-01-01','language':r['language'],'lang_code':LANG.get(r['language'],'und'),'topics':r['topics'],'source_url':r['source_url'],'detail_url':r['detail_url'],'file':str(dst)})
            print('ok',r['title'],flush=True)
        except Exception as e:
            bad.append({'slug':r['slug'],'error':repr(e)});print('BAD',r['slug'],repr(e),flush=True)
    json.dump(manifest,open(IN/'manifest.json','w'),ensure_ascii=False,indent=1);json.dump(bad,open(IN/'prepare_bad.json','w'),ensure_ascii=False,indent=1)
    print('prepared',len(manifest),'bad',len(bad))
if __name__=='__main__':main()
