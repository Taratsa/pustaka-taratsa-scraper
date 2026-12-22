#!/usr/bin/env python3
"""Fetch and normalize the complete Majalah Sedane WordPress inventory."""
from __future__ import annotations
import json,time,re
from pathlib import Path
import requests
from lxml import html
ROOT=Path(__file__).resolve().parent;OUT=ROOT/'output/majalah_sedane';OUT.mkdir(parents=True,exist_ok=True)
BASE='https://majalahsedane.org';UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
s=requests.Session();s.headers.update({'User-Agent':UA})
posts=[]
for page in range(1,8):
 r=s.get(BASE+'/wp-json/wp/v2/posts',params={'per_page':100,'page':page,'_fields':'id,date,modified,slug,link,title,content,excerpt,author,featured_media,categories,tags,authors,ppma_author'},timeout=120);r.raise_for_status();batch=r.json()
 if int(r.headers.get('X-WP-Total','0'))!=691 or int(r.headers.get('X-WP-TotalPages','0'))!=7:raise RuntimeError('REST total changed')
 posts.extend(batch);print(f'posts page {page}: {len(batch)}, accumulated {len(posts)}',flush=True);time.sleep(.5)
if len(posts)!=691 or len({p['id'] for p in posts})!=691:raise RuntimeError('Post reconciliation failed')
def get_tax(kind):
 out={};page=1
 while True:
  r=s.get(BASE+f'/wp-json/wp/v2/{kind}',params={'per_page':100,'page':page,'_fields':'id,name,count,parent'},timeout=90);r.raise_for_status();batch=r.json()
  for x in batch:out[x['id']]=x['name']
  if len(batch)<100:break
  page+=1;time.sleep(.5)
 return out
cats=get_tax('categories');tags=get_tax('tags')
media={};media_ids=sorted({p['featured_media'] for p in posts if p.get('featured_media')})
for i in range(0,len(media_ids),60):
 chunk=media_ids[i:i+60];r=s.get(BASE+'/wp-json/wp/v2/media',params={'include':','.join(map(str,chunk)),'per_page':60,'_fields':'id,source_url,alt_text,caption,media_details,media_type'},timeout=120);r.raise_for_status()
 for m in r.json():
  d=m.get('media_details') or {};media[str(m['id'])]={'url':m.get('source_url'),'alt':m.get('alt_text') or '', 'caption':html.fromstring('<div>'+((m.get('caption') or {}).get('rendered') or '')+'</div>').text_content().strip(),'width':d.get('width'),'height':d.get('height'),'type':m.get('media_type')}
 print(f'media {min(i+60,len(media_ids))}/{len(media_ids)}',flush=True);time.sleep(.4)
ID_WORDS=set('yang dan di ke dari untuk dalam dengan pada adalah ini itu tidak akan sebagai oleh karena atau jika juga dapat lebih telah masih terhadap menjadi'.split())
EN_WORDS=set('the and of to in for with is are was were that this from by has have as be or on if also can more'.split())
normalized=[];author_counts={};subject_counts=[];image_audit=[];language_counts={'ind':0,'eng':0}
for p in posts:
 auth=p.get('authors') or [];names=[]
 for a in auth:
  n=(a.get('display_name') or '').strip()
  if n and n not in names:names.append(n)
 if not names:names=['Tim Redaksi']
 creator=' & '.join(names);author_counts[creator]=author_counts.get(creator,0)+1
 subjects=[];seen=set()
 for tid in (p.get('categories') or [])+(p.get('tags') or []):
  n=cats.get(tid) or tags.get(tid)
  if n and n.casefold() not in seen:subjects.append(n);seen.add(n.casefold())
 body=p['content']['rendered'] or '';tree=html.fromstring('<div>'+body+'</div>')
 ims=[{k:el.get(k) for k in ('src','srcset','data-src','data-lazy-src','data-original','data-srcset','alt','title') if el.get(k)} for el in tree.xpath('.//img')]
 image_audit.append({'id':p['id'],'count':len(ims),'images':ims})
 words=re.findall(r'[a-z]+',tree.text_content().lower());id_n=sum(w in ID_WORDS for w in words);en_n=sum(w in EN_WORDS for w in words)
 lang='eng' if en_n>id_n*1.5 else 'ind';language_counts[lang]+=1
 normalized.append({'id':p['id'],'date':p['date'],'modified':p.get('modified'),'slug':p['slug'],'link':p['link'],'title':p['title'],'content':p['content'],'excerpt':p['excerpt'],'author':p['author'],'authors':auth,'creator':creator,'creators':names,'featured_media':p.get('featured_media') or 0,'categories':p.get('categories') or [],'tags':[],'subject_names':subjects,'language':lang})
 subject_counts.append(len(subjects))
all_subjects=sorted({n for p in normalized for n in p['subject_names']},key=str.casefold);subject_map={i+1:n for i,n in enumerate(all_subjects)};subject_ids={n:i for i,n in subject_map.items()}
for p in normalized:p['categories']=[subject_ids[n] for n in p['subject_names']]
with (OUT/'posts.jsonl').open('w',encoding='utf-8') as f:
 for p in normalized:f.write(json.dumps(p,ensure_ascii=False)+chr(10))
(OUT/'categories.json').write_text(json.dumps([{'id':i,'name':n} for i,n in subject_map.items()],ensure_ascii=False,indent=1))
(OUT/'media.json').write_text(json.dumps(media,ensure_ascii=False,indent=1));(OUT/'taxonomy.json').write_text(json.dumps({'categories':cats,'tags':tags},ensure_ascii=False,indent=1));(OUT/'posts_raw.json').write_text(json.dumps(posts,ensure_ascii=False),encoding='utf-8');(OUT/'image_audit.json').write_text(json.dumps(image_audit,ensure_ascii=False,indent=1))
summary={'rest_total':691,'unique_ids':len({p['id'] for p in posts}),'sitemap_posts':692,'sitemap_only':['https://majalahsedane.org/blog/'],'featured_media_ids':len(media_ids),'featured_media_fetched':len(media),'categories':len(cats),'tags':len(tags),'posts_authored_by':author_counts,'language_counts':language_counts,'subjects_per_post':{'min':min(subject_counts),'median':sorted(subject_counts)[len(subject_counts)//2],'max':max(subject_counts)},'image_occurrences':sum(x['count'] for x in image_audit),'posts_with_images':sum(x['count']>0 for x in image_audit)}
(OUT/'inventory_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=1));print(json.dumps(summary,ensure_ascii=False,indent=1))
