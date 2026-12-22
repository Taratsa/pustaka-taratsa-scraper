#!/usr/bin/env python3
from __future__ import annotations
import json, re, subprocess, tempfile, statistics
from pathlib import Path
import requests
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parent
OUT=ROOT/'output/wikisource_indeks_terbitan_berkala'
SCRATCH=Path.home()/'.hermes/cache/scratch/ocr_compress_targeted'; SCRATCH.mkdir(parents=True,exist_ok=True)
URL='http://100.73.167.16:8020/ocr/raw'

def tok(s): return set(re.findall(r'[a-z0-9]+',(s or '').lower()))
def jac(a,b):
 x,y=tok(a),tok(b)
 return 1 if not x and not y else (0 if not x or not y else len(x&y)/len(x|y))
def render(pdf,page,td):
 stem=td/(pdf.stem+f'-p{page}')
 subprocess.run(['pdftoppm','-f',str(page),'-l',str(page),'-scale-to','1100','-png','-singlefile',str(pdf),str(stem)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
 return Path(str(stem)+'.png')
def ocr(img):
 r=requests.post(URL,data=img.read_bytes(),headers={'Content-Type':'image/png'},timeout=300);r.raise_for_status()
 return '\n'.join(x.get('text','') for x in r.json().get('results',[]))
def gs(src,out,dpi):
 cmd=['gs','-q','-dNOPAUSE','-dBATCH','-dSAFER','-sDEVICE=pdfwrite','-dCompatibilityLevel=1.5','-dDetectDuplicateImages=true','-dDownsampleColorImages=true','-dColorImageDownsampleType=/Bicubic',f'-dColorImageResolution={dpi}','-dColorImageDownsampleThreshold=1.0','-dDownsampleGrayImages=true','-dGrayImageDownsampleType=/Bicubic',f'-dGrayImageResolution={dpi}','-dGrayImageDownsampleThreshold=1.0','-dDownsampleMonoImages=true',f'-dMonoImageResolution={dpi*2}','-dAutoFilterColorImages=false','-dColorImageFilter=/DCTEncode','-dAutoFilterGrayImages=false','-dGrayImageFilter=/DCTEncode','-dJPEGQ=90',f'-sOutputFile={out}',str(src)]
 subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
latest={}
for l in (OUT/'prepare_manifest.jsonl').read_text().splitlines():
 if l.strip():
  r=json.loads(l)
  if r.get('status')=='prepared':latest[r['index_title']]=r
cases=[('Majalah Horison 07/1969',[450,430,420,400,380,350,300]),('Mingguan Djaja',[600,550,500,450,400,350,300]),('Majalah Annoer 16/1932',[600,550,500,450,400,350,300,250]),('Pembangun Kebedjikan Taon Ka 7 No. 83',[100,96,90,85,80,72])]
allres=[]
for title,dpis in cases:
 r=next(x for x in latest.values() if x['title']==title);src=Path(r['prepared_path']); n=len(PdfReader(str(src),strict=False).pages)
 pages=sorted({max(1,n//5),max(1,n//2),max(1,n-n//5)})
 with tempfile.TemporaryDirectory(dir=SCRATCH) as td0:
  td=Path(td0); base={p:ocr(render(src,p,td)) for p in pages}
  for dpi in dpis:
   out=td/f'{dpi}.pdf';gs(src,out,dpi)
   scores=[]
   for p in pages:
    got=ocr(render(out,p,td)); scores.append(round(jac(base[p],got),4))
   row={'title':title,'dpi':dpi,'bytes':out.stat().st_size,'pages':pages,'scores':scores,'min':min(scores),'avg':round(statistics.mean(scores),4)}
   allres.append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
(SCRATCH/'targeted.json').write_text(json.dumps(allres,ensure_ascii=False,indent=2))
print('RESULT',SCRATCH/'targeted.json')
