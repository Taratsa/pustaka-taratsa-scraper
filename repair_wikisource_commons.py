#!/usr/bin/env python3
"""Repair Commons metadata fields in the complete Wikisource inventory."""
from __future__ import annotations
import html, json, time
from pathlib import Path
import requests
from lxml import html as lh

ROOT=Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper')
OUT=ROOT/'output/wikisource_indeks_terbitan_berkala'
INV=OUT/'inventory.jsonl'; TMP=OUT/'inventory_repaired.jsonl'
UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'

def text_field(root, ident):
    nodes=root.xpath(f'//*[@id="{ident}"]/following-sibling::td[1]')
    return ' '.join(nodes[0].text_content().split()) if nodes else ''

def license_field(root):
    nodes=root.xpath('//*[contains(concat(" ",normalize-space(@class)," ")," licensetpl_short ")]')
    for n in nodes:
        v=' '.join(n.text_content().split())
        if v: return v
    body=' '.join(root.text_content().split())
    for marker in ('Public domain','CC BY-SA 4.0','CC BY-SA 3.0','CC BY 4.0','CC0'):
        if marker.lower() in body.lower(): return marker
    return ''

def rights_class(lic):
    x=(lic or '').lower()
    if 'public domain' in x or 'domain publik' in x: return 'public-domain'
    if 'cc by' in x or 'cc0' in x or 'creative commons' in x: return 'cc-permissive'
    return 'unknown'

def repair(row, s, delay):
    url=row.get('commons_url','')
    if not url: return row
    time.sleep(delay)
    try:
        r=s.get(url,timeout=60)
    except Exception as exc:
        row['commons_repair_error']=repr(exc); return row
    row['commons_http_repair']=r.status_code
    if r.status_code!=200:
        row['commons_repair_error']=f'HTTP {r.status_code}'; return row
    r.encoding='utf-8'
    root=lh.fromstring(r.content)
    row['commons_author']=text_field(root,'fileinfotpl_aut') or text_field(root,'fileinfotpl_creator')
    row['commons_date']=text_field(root,'fileinfotpl_date')
    row['commons_source']=text_field(root,'fileinfotpl_src') or text_field(root,'fileinfotpl_source')
    row['commons_description']=text_field(root,'fileinfotpl_desc')
    row['license']=license_field(root)
    row['rights_class']=rights_class(row['license'])
    # Keep the original URL, but refresh it if the repaired page has a better
    # canonical upload.wikimedia link.
    candidates=[]
    for a in root.xpath('//a[@href]'):
        href=html.unescape(a.get('href') or '')
        if href.startswith('https://upload.wikimedia.org/') and href.lower().split('?',1)[0].endswith(('.pdf','.djvu')):
            candidates.append(href.split('?',1)[0])
    if candidates: row['original_url']=candidates[0]
    return row

def main():
    import argparse
    ap=argparse.ArgumentParser(); ap.add_argument('--delay',type=float,default=1.0); a=ap.parse_args()
    rows=[json.loads(l) for l in INV.read_text(encoding='utf-8').splitlines() if l.strip()]
    s=requests.Session(); s.headers['User-Agent']=UA
    with TMP.open('w',encoding='utf-8') as out:
        for i,row in enumerate(rows,1):
            row=repair(row,s,a.delay)
            out.write(json.dumps(row,ensure_ascii=False)+'\n'); out.flush()
            print(f'{i}/{len(rows)} {row.get("title","")[:55]} | author={bool(row.get("commons_author"))} date={bool(row.get("commons_date"))} src={bool(row.get("commons_source"))} lic={row.get("license","")}',flush=True)
    TMP.replace(INV)
    print('repaired',len(rows))
if __name__=='__main__': main()
