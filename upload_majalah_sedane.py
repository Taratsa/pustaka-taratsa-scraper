#!/usr/bin/env python3
"""Upload Majalah Sedane EPUBs; exact-title dedupe, folded server metadata, live verification."""
from __future__ import annotations
import fcntl,hashlib,html,json,os,re,shutil,time,zipfile
from pathlib import Path
from lxml import etree
import requests
ROOT=Path(__file__).resolve().parent;OUT=ROOT/'output/majalah_sedane';MAN=OUT/'books_manifest.json';LOG=OUT/'upload_manifest.jsonl';LOCK=OUT/'upload.lock';TMP=OUT/'upload_tmp';TMP.mkdir(exist_ok=True)
BASE='https://pustaka.taratsa.id';UA='Hermes-Upload/1.0';COOKIE=Path.home()/'.hermes/skills/productivity/pustaka-taratsa-upload/cookies.env';NS={'opf':'http://www.idpf.org/2007/opf','dc':'http://purl.org/dc/elements/1.1/'}
def fold_text(x):
 import unicodedata
 x=(x or '').replace('–','-').replace('—','-').replace('‘',"'").replace('’',"'").replace('“','"').replace('”','"').replace('…','...')
 return unicodedata.normalize('NFKD',x).encode('ascii','ignore').decode().strip()
def session():
 s=requests.Session();s.headers['User-Agent']=UA
 for line in COOKIE.read_text().splitlines():
  if '=' in line and not line.lstrip().startswith('#'):
   k,v=line.split('=',1);k=k.strip();v=v.strip()
   if k in ('cf_clearance','session','remember_token'):
    s.cookies.set(k,v,domain='.taratsa.id');s.cookies.set(k,v,domain='pustaka.taratsa.id')
 return s
def inspect_epub(p):
 with zipfile.ZipFile(p) as z:
  assert z.infolist()[0].filename=='mimetype' and z.infolist()[0].compress_type==zipfile.ZIP_STORED and z.read('mimetype')==b'application/epub+zip'
  c=etree.fromstring(z.read('META-INF/container.xml'));opfp=c.xpath('//*[local-name()="rootfile"]/@full-path')[0];opf=etree.fromstring(z.read(opfp));md=opf.find('opf:metadata',NS)
  fields={f:[x.text or '' for x in md.findall('dc:'+f,NS)] for f in ('title','creator','publisher','date','language','description','rights','source','identifier')}
  assert all(fields[k] and any(v.strip() for v in fields[k]) for k in fields),fields
  assert fields['publisher'][0]=='Lembaga Informasi Perburuhan Sedane (LIPS)',fields['publisher']
  for it in opf.find('opf:manifest',NS):
   href=it.get('href');full=str(Path(opfp).parent/href)
   assert full in z.namelist(),full
   if href.endswith(('.xhtml','.html')):etree.fromstring(z.read(full))
  for n in z.namelist():
   if n.endswith(('.xhtml','.html')):
    root=etree.fromstring(z.read(n))
    for src in root.xpath('//*[local-name()="img"]/@src'):
     assert not src.startswith(('http:','https:')),src
  return fields

PUBLISHER='Lembaga Informasi Perburuhan Sedane (LIPS)'
def check(s,title):
 for attempt in range(4):
  r=s.get(BASE+'/api/webhook/check',params={'title':title,'format':'epub','publisher':PUBLISHER,'limit':100},timeout=60)
  if r.status_code==401:raise RuntimeError('Auth session expired (401)')
  if r.status_code==200:return r.json()
  if r.status_code not in (429,500,502,503,504,520,521,522,524):raise RuntimeError(f'check HTTP {r.status_code}: {r.text[:160]}')
  time.sleep(5*(attempt+1))
 raise RuntimeError(f'Transient check unavailable HTTP {r.status_code}')
def exact(d):
 for x in d.get('results',[]) or []:
  if x.get('exact_match') and 'epub' in {str(v).lower() for v in (x.get('formats') or [])}:return x
 return None
def download(s,bid):
 a=requests.Session();a.headers['User-Agent']=UA
 r=a.get(f'{BASE}/download/{bid}/epub',timeout=300)
 if r.status_code==200 and r.content[:2]==b'PK':return r.content,'download'
 rd=a.get(f'{BASE}/read/{bid}/epub',timeout=60);rd.encoding='utf-8';m=re.search(r'["\'](/files/%d/epub/[^"\']+)'%bid,rd.text)
 if m:
  q=a.get(BASE+m.group(1),timeout=300)
  if q.status_code==200 and q.content[:2]==b'PK':return q.content,'files'
 return b'',f'download-{r.status_code}'
def main(only=None):
 with LOCK.open('w') as lf:
  try:fcntl.flock(lf,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except OSError:print('another uploader running; exit');return 0
  rows=json.loads(MAN.read_text());prior={}
  if LOG.exists():
   for line in LOG.read_text().splitlines():
    if line.strip():r=json.loads(line);prior[r['source_id']]=r
  s=session();queue=[r for r in rows if prior.get(r['id'],{}).get('status') not in ('uploaded','exists') and (not only or r['id'] in only)]
  print(f'manifest={len(rows)} prior={len(prior)} queue={len(queue)}',flush=True)
  for n,row in enumerate(queue,1):
   p=Path(row['file']);rec={'source_id':row['id'],'title':row['title'],'file':str(p),'source_url':row['link'],'sha256':row.get('sha256'),'bytes':p.stat().st_size if p.exists() else 0}
   try:
    if not p.exists():raise FileNotFoundError(p)
    fields=inspect_epub(p);assert fields['title'][0]==row['title']
    folded=TMP/p.name
    # Fold only server-problem fields in upload copy; preserve Unicode title in OPF.
    with zipfile.ZipFile(p) as zi:
     parts=[(i.filename,zi.read(i.filename)) for i in zi.infolist()]
    with zipfile.ZipFile(folded,'w') as zo:
     for name,data in parts:
      if name.endswith('.opf'):
       root=etree.fromstring(data);md=root.find('opf:metadata',NS)
       for k in ('creator','publisher'):
        for el in md.findall('dc:'+k,NS):el.text=fold_text(el.text or '')
       data=etree.tostring(root,xml_declaration=True,encoding='UTF-8')
      if name=='mimetype':zo.writestr('mimetype',data,compress_type=zipfile.ZIP_STORED)
      else:zo.writestr(name,data,compress_type=zipfile.ZIP_DEFLATED)
    sent=inspect_epub(folded);assert sent['title'][0]==fields['title'][0];assert sent['publisher'][0]==fold_text('Lembaga Informasi Perburuhan Sedane (LIPS)')
    hit=exact(check(s,row['title']))
    if hit:rec.update(status='exists',book_id=hit.get('book_id'));print(n,'EXISTS',hit.get('book_id'),row['title'][:65],flush=True)
    else:
     with folded.open('rb') as fh:r=s.post(BASE+'/api/webhook/upload',files={'file':(folded.name,fh,'application/epub+zip')},timeout=900)
     try:b=r.json()
     except ValueError:b={'text':r.text[:300]}
     bid=b.get('book_id') if isinstance(b,dict) else None
     if r.status_code in (502,503,520,522,524) or not bid:
      time.sleep(20);hit=exact(check(s,row['title']))
      if hit:bid=hit.get('book_id')
     if not bid:raise RuntimeError(f'POST HTTP {r.status_code}: {str(b)[:180]}')
     rec.update(status='verify_pending',book_id=int(bid),http=r.status_code);_append(rec)
     data,route=download(s,int(bid))
     if not data:rec.update(status='verify_pending',verify_route=route)
     else:
      with zipfile.ZipFile(__import__('io').BytesIO(data)) as z:
       c=etree.fromstring(z.read('META-INF/container.xml'));opfp=c.xpath('//*[local-name()="rootfile"]/@full-path')[0];opf=etree.fromstring(z.read(opfp));md=opf.find('opf:metadata',NS)
       live={k:[e.text or '' for e in md.findall('dc:'+k,NS)] for k in ('title','creator','publisher','date','language','description','rights')}
      assert live['title'][0]==row['title'];assert live['publisher'][0]==fold_text('Lembaga Informasi Perburuhan Sedane (LIPS)');assert live['language'][0]==row.get('language','ind')
      rec.update(status='uploaded',verify_route=route,live_bytes=len(data),live_sha256=hashlib.sha256(data).hexdigest(),sha_equal=hashlib.sha256(data).hexdigest()==hashlib.sha256(folded.read_bytes()).hexdigest(),live_metadata=live)
     print(n,'UPLOADED',bid,rec.get('verify_route'),row['title'][:65],flush=True)
   except Exception as e:
    rec.update(status='failed',error=f'{type(e).__name__}: {e}'[:240]);print(n,'FAILED',row['title'][:60],rec['error'],flush=True)
   _append(rec);time.sleep(12)
  print('done',flush=True)

def _append(r):
 with LOG.open('a',encoding='utf-8') as f:f.write(json.dumps(r,ensure_ascii=False)+'\n');f.flush();os.fsync(f.fileno())
if __name__=='__main__':
 import sys
 only={int(x) for x in sys.argv[1].split(',')} if len(sys.argv)>1 else None
 raise SystemExit(main(only))
