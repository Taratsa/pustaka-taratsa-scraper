import json,re,unicodedata,collections
from pypdf import PdfReader
MONTHS={'januari':1,'january':1,'februari':2,'february':2,'maret':3,'march':3,'april':4,'mei':5,'may':5,'juni':6,'june':6,'juli':7,'july':7,'agustus':8,'august':8,'september':9,'oktober':10,'october':10,'november':11,'desember':12,'december':12}
MRE='|'.join(MONTHS)
def colophon(path):
    pr=PdfReader(path)
    for i in range(min(10,len(pr.pages))):
        t=re.sub(r'\s+',' ',pr.pages[i].extract_text() or '')
        if re.search(r'Penerbit Antinomi|Published by Antinomi|Antinomi Institute',t): return i+1,t
    return None,''
rows=[r for r in json.load(open('output/antinomi/books.json')) if r['download']['status']=='ok']
out=[]
for r in rows:
    f=r.get('fields',{}); pg,t=colophon(r['download']['file'])
    site_year=re.search(r'\d{4}',f.get('Tahun','') or '')
    site_year=int(site_year.group()) if site_year else None
    # month/year of THIS e-book edition, from the printed colophon; the latest dated edition line wins
    cands=[(int(y),MONTHS[m.lower()]) for m,y in re.findall(r'\b('+MRE+r')\s+(\d{4})\b',t,re.I)]
    ed=re.findall(r'(?:Edisi\s+[IVX]+|Terbitan\s+(?:Pertama|kedua)|First Published|Cetakan\s+\w+)[^:]{0,12}:?\s*(?:'+MRE+r')\s+\d{4}[^.]{0,12}',t,re.I)
    ebook=[(int(y),MONTHS[m.lower()]) for m,y in re.findall(r'\b('+MRE+r')\s+(\d{4})\s*\(e-?book\)',t,re.I)]
    chosen=None; src=None
    if site_year:
        same=[c for c in (ebook or cands) if c[0]==site_year]
        if same: chosen=max(same); src='site Tahun + colophon month'
        else: chosen=(site_year,None); src='site Tahun (year only)'
    elif ebook:
        chosen=max(ebook); src='colophon e-book edition (site Tahun absent)'
    date=None if not chosen else (f'{chosen[0]}-{chosen[1]:02d}-01' if chosen[1] else f'{chosen[0]}-01-01')
    isbn_pdf=re.findall(r'ISBN\s*(97[89][\d-]{10,16})',t)
    lic='CC BY 4.0' if re.search(r'Creative Commons Attribution 4|Creative Commons Atribusi 4|CC BY 4',t) else None
    rights=re.search(r'(Buku ini dapat diunduh[^.]*\.[^.]*\.)',t)
    lang='eng' if re.match(r'The Ontological',r['title']) else 'ind'
    out.append({'slug':r['slug'],'title':r['title'],'byline':r['author'],'penulis':f.get('Penulis'),'editor':f.get('Editor'),'translator':f.get('Alih bahasa'),
        'format_label':f.get('Format'),'extent':f.get('Tebal'),'site_year':site_year,'date':date,'date_source':src,'isbn_site':f.get('ISBN'),'eisbn_site':f.get('e-ISBN'),
        'isbn_colophon':isbn_pdf,'license':lic,'rights_text':rights.group(1) if rights else None,'language':lang,'publisher':'Antinomi Institute',
        'publisher_place':'Yogyakarta' if 'Yogyakarta' in t else None,'description':r['description'],'meta_description':r['meta_description'],'url':r['url'],
        'download_url':'https://antinomi.org'+r['download_href'] if r.get('download_href') else None,'file':r['download']['file'],'sha256':r['download']['sha256'],'pages':r['download']['pages'],'bytes':r['download']['bytes'],'colophon_page':pg})
json.dump(out,open('output/antinomi/meta.json','w'),ensure_ascii=False,indent=1)
print('built',len(out))
gap=collections.defaultdict(list)
for m in out:
    for k in ('byline','date','publisher','description','language','isbn_site','license','translator','editor','penulis'):
        if not m.get(k): gap[k].append(m['slug'][:28])
print('GAPS:'); [print(f'  {k}: {v}') for k,v in gap.items()]
for m in out: print(f"{m['slug'][:30]:30} {m['date']} [{m['date_source']}] lic={m['license']} isbn_site={(m['isbn_site'] or '-')[:20]} col={m['isbn_colophon']}")
