import json, io, zipfile, time, collections, importlib.util, requests
from lxml import etree
spec=importlib.util.spec_from_file_location('u','upload_majalah_sedane.py');u=importlib.util.module_from_spec(spec);spec.loader.exec_module(u)
NS=u.NS
rows={r['id']:r for r in json.load(open('output/majalah_sedane/books_manifest.json'))}
last={}
for l in open('output/majalah_sedane/upload_manifest.jsonl',encoding='utf-8'):
    r=json.loads(l)
    if r.get('book_id'): last[r['source_id']]=r['book_id']
out={}
a=requests.Session(); a.headers['User-Agent']=u.UA
PUB=u.fold_text('Lembaga Informasi Perburuhan Sedane (LIPS)')
for sid,bid in sorted(last.items()):
    row=rows[sid]; rec={'source_id':sid,'book_id':bid}
    for attempt in range(4):
        r=a.get(f'{u.BASE}/download/{bid}/epub',timeout=300)
        if r.status_code==200 and r.content[:2]==b'PK': break
        time.sleep(5*(attempt+1))
    rec['http']=r.status_code
    if r.status_code==200 and r.content[:2]==b'PK':
        try:
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                op=etree.fromstring(z.read('META-INF/container.xml')).xpath('//*[local-name()="rootfile"]/@full-path')[0]
                md=etree.fromstring(z.read(op)).find('opf:metadata',NS)
                g=lambda k: md.findtext('dc:'+k,namespaces=NS)
                rec.update(title=g('title'),creator=g('creator'),publisher=g('publisher'),language=g('language'))
                rec['title_ok']=rec['title']==row['title']
                rec['pub_ok']=rec['publisher']==PUB
                rec['creator_ok']=rec['creator']==row['author']
                rec['lang_ok']=rec['language'] in (row.get('language'),{'ind':'id','eng':'en'}.get(row.get('language')))
        except Exception as e: rec['error']=f'{type(e).__name__}: {e}'[:120]
    else: rec['error']='download failed'
    out[sid]=rec
    time.sleep(1)
json.dump(out,open('output/majalah_sedane/live_verify.json','w',encoding='utf-8'),ensure_ascii=False,indent=1)
c=collections.Counter()
for v in out.values():
    c['http_'+str(v['http'])]+=1
    if v.get('title_ok'): c['title_ok']+=1
    if v.get('pub_ok'): c['pub_ok']+=1
    if v.get('creator_ok'): c['creator_ok']+=1
    if v.get('lang_ok'): c['lang_ok']+=1
    if 'error' in v: c['error']+=1
print('checked',len(out),dict(c))
for v in [v for v in out.values() if not (v.get('title_ok') and v.get('pub_ok') and v.get('creator_ok'))][:15]: print('MISMATCH',v)
