#!/usr/bin/env python3
"""Enrich Wikisource periodical inventory into upload-ready metadata rows."""
from __future__ import annotations
import json, re, time, unicodedata
from pathlib import Path
import requests

ROOT=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT=ROOT/'output/wikisource_indeks_terbitan_berkala'
INV=OUT/'inventory.jsonl'; ENR=OUT/'inventory_enriched.jsonl'
UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
MONTHS={'january':'01','february':'02','march':'03','april':'04','may':'05','june':'06','july':'07','august':'08','september':'09','october':'10','november':'11','december':'12','januari':'01','februari':'02','maret':'03','april':'04','mei':'05','juni':'06','juli':'07','agustus':'08','september':'09','oktober':'10','november':'11','desember':'12'}

def ascii_fold(v):
    return unicodedata.normalize('NFKD', v or '').encode('ascii','ignore').decode()

def year_of(*vals):
    for v in vals:
        m=re.search(r'\b(1[5-9]\d{2}|20\d{2})\b',str(v or ''))
        if m: return m.group(1)
    return ''

def date_from_text(v):
    s=str(v or '').lower()
    y=year_of(s)
    if not y: return '', ''
    for name,num in MONTHS.items():
        m=re.search(r'\b(?:\d{1,2}\s+)?'+name+r'\s+'+y+r'\b',s)
        if m:
            dm=re.search(r'\b(\d{1,2})\s+'+name+r'\s+'+y+r'\b',m.group(0))
            return f'{y}-{num}-{int(dm.group(1)):02d}' if dm else f'{y}-{num}-01', 'date'
    return f'{y}-01-01', 'year'

def ia_id(source):
    m=re.search(r'Internet Archive identifier:\s*(.*?)(?=Internet Archive source|$)',source or '')
    return m.group(1) if m else ''

def clean_author(v):
    v=(v or '').strip()
    if v.lower() in ('author','date','description','source'): return ''
    return v

def main():
    rows=[json.loads(l) for l in INV.read_text(encoding='utf-8').splitlines() if l.strip()]
    s=requests.Session(); s.headers['User-Agent']=UA
    ia_cache={}
    for r in rows:
        ident=ia_id(r.get('commons_source',''))
        if ident and ident not in ia_cache:
            time.sleep(1)
            try:
                q=s.get('https://archive.org/metadata/'+ident,timeout=60)
                ia_cache[ident]=q.json().get('metadata',{}) if q.status_code==200 else {}
            except Exception: ia_cache[ident]={}
        md=ia_cache.get(ident,{})
        r['ia_identifier']=ident
        r['ia_metadata']={k:md.get(k) for k in ['title','creator','date','year','publisher','description','language','identifier']} if md else {}
        # Source-faithful field precedence: Wikisource index, then Commons,
        # then IA metadata. Use explicit [s.n.] only when the source has no
        # publisher; never call the hosting platform the publisher.
        a=(r.get('author') or '').strip() or clean_author(r.get('commons_author')) or (str(md.get('creator') or '').strip() if md else '')
        p=(r.get('publisher') or '').strip()
        # Commons often stores a publisher credit in the author slot or in
        # prose; extract only the imprint, not place/year/page-count suffixes.
        pub_candidates=[]
        for v in (r.get('commons_author',''), r.get('commons_description','')):
            m=re.search(r'(?:Penerbit|Publisher)\s*:\s*(.*?)(?=\s+(?:Djakarta|Jakarta|Tahun|Year|Jumlah|Pages?)\b|$)', v or '', re.I)
            if m: pub_candidates.append(m.group(1).strip(' ;,.'))
        if not p and pub_candidates: p=pub_candidates[0]
        if not p:
            p=(str(md.get('publisher') or '').strip() if md else '')
        if not p: p='[s.n.]'
        # A publisher-labelled Commons author is not an author. If no
        # individual creator is supplied, use the named institution/imprint
        # as the collective author; otherwise use the explicit creator.
        if (r.get('commons_author','') or '').strip().lower().startswith(('penerbit:', 'publisher:')):
            a=p
        if not a: a='[s.n.]'
        a=re.sub(r'^(Penerbit|Publisher)\s*:\s*','',a,flags=re.I).strip() or '[s.n.]'
        date,basis=date_from_text(r.get('commons_date') or r.get('year') or r.get('title') or md.get('date') or md.get('year'))
        if not date and md:
            date,basis=date_from_text(md.get('date') or md.get('year'))
        r['upload_title']=r.get('title') or r['index_title'].removeprefix('Indeks:').rsplit('.',1)[0]
        r['upload_author']=a
        r['upload_publisher']=p
        r['upload_date']=date
        r['date_basis']=basis or 'unknown'
        r['upload_language']='ind'
        r['description']=r['upload_description']='; '.join(x for x in [
            'Wikisumber bahasa Indonesia',
            'Sumber indeks: '+r.get('index_url',''),
            'Berkas scan: '+r.get('original_url',''),
            'Commons: '+r.get('commons_url',''),
            'Sumber asli: '+r.get('commons_source',''),
            'Lisensi: '+r.get('license',''),
            r.get('commons_description',''),
            'Tanggal berdasarkan '+r['date_basis']
        ] if x)
        r['source_url']=r.get('original_url','')
        r['publisher']=r['upload_publisher']
        r['author']=r['upload_author']
        r['date']=r['upload_date']
        r['language']=r['upload_language']
        r['rights_text']=r.get('license') or '[rights not stated]'
        r['metadata_complete']=bool(r['upload_title'] and r['upload_author'] and r['upload_publisher'] and r['upload_date'] and r.get('original_url') and r.get('license'))
    ENR.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')
    from collections import Counter
    print(json.dumps({'rows':len(rows),'complete':sum(r['metadata_complete'] for r in rows),'incomplete':sum(not r['metadata_complete'] for r in rows),'incomplete_reasons':Counter(','.join(k for k in ['upload_author','upload_publisher','upload_date','license','original_url'] if not r.get(k)) for r in rows if not r['metadata_complete'])},ensure_ascii=False,indent=2))
    for r in rows:
        if not r['metadata_complete']: print('INCOMPLETE',r['index_title'],r['upload_title'],r['upload_author'],r['upload_publisher'],r['upload_date'],r['license'])
if __name__=='__main__': main()
