
import json, requests
from pathlib import Path
BASE="https://pustaka.taratsa.id"
p = Path.home()/".hermes/skills/productivity/pustaka-taratsa-upload/cookies.env"
ck={}
for line in p.read_text().splitlines():
    if "=" in line and not line.lstrip().startswith("#"):
        k,v=line.split("=",1); ck[k.strip()]=v.strip()
s=requests.Session(); s.headers["User-Agent"]="Hermes-Upload/1.0"
for k,v in ck.items():
    s.cookies.set(k,v,domain=".taratsa.id"); s.cookies.set(k,v,domain="pustaka.taratsa.id")

rows=[json.loads(l) for l in open("output/majalah_kutilang_gdrive/prepare_manifest.jsonl")]
out=[]
for r in rows:
    resp=s.get(BASE+"/api/webhook/check",params={"title":r["title"].replace(",",""),"format":"pdf"},timeout=60)
    j=resp.json() if resp.status_code==200 else {"http":resp.status_code}
    out.append({"title":r["title"],"http":resp.status_code,"count":j.get("count"),"exact":j.get("exact_match"),"dup":j.get("is_duplicate"),"partial":j.get("partial"),"n_results":len(j.get("results") or [])})
print("checked",len(out))
for o in out:
    print(f'{o["http"]} count={o["count"]} exact={o["exact"]} dup={o["dup"]} partial={o["partial"]} :: {o["title"][:70]}')
json.dump(out,open("output/majalah_kutilang_gdrive/dupe_check.json","w"),ensure_ascii=False,indent=1)

print("\nSERIES PROBES")
for q in ["Kutilang","Suropati","Waspada","Kalawarta"]:
    r1=s.get(BASE+"/api/webhook/check",params={"title":q,"format":"pdf"},timeout=60).json()
    print(q,"count",r1.get("count"),"exact",r1.get("exact_match"),"partial",r1.get("partial"))
    for it in (r1.get("results") or [])[:4]:
        print("   -",it.get("title"),"|",it.get("url") or it.get("book_id"),"|",it.get("formats"))
