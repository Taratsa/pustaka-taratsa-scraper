import json,time,urllib.parse
from pathlib import Path
from urllib.request import Request,urlopen
import pypdf
OUT=Path('output/antikorupsi_laporan_akhir_tahun'); files=OUT/'files'; UA='PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
rows=[r for r in json.load(open(OUT/'archive_match.json')) if int(r['report_year']) in (2009,2010,2011)]
for r in rows:
    y=r['report_year']; a=r['archive']; dest=files/f'{y}_Laporan_Akhir_Tahun_ICW.pdf'; u=f"https://web.archive.org/web/{a['ts']}id_/{urllib.parse.quote(a['url'],safe=':/%')}"
    for i in range(8):
        try:
            with urlopen(Request(u,headers={'User-Agent':UA}),timeout=900) as q: data=q.read()
            dest.write_bytes(data)
            try: pages=len(pypdf.PdfReader(str(dest),strict=False).pages)
            except Exception: pages=0
            print(y,i+1,len(data),pages,flush=True)
            if pages: break
        except Exception as e: print(y,'ERR',i+1,e,flush=True)
        time.sleep(30+15*i)
    time.sleep(8)
