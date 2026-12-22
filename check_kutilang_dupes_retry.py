
import json, time, requests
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

res=json.load(open("output/majalah_kutilang_gdrive/dupe_check.json"))
todo=[r for r in res if r["http"]!=200]
print("retrying",len(todo))
for r in todo:
    for attempt in range(4):
        try:
            resp=s.get(BASE+"/api/webhook/check",params={"title":r["title"].replace(",",""),"format":"pdf"},timeout=60)
        except Exception as exc:
            print("EXC",exc); time.sleep(5); continue
        if resp.status_code==200:
            j=resp.json()
            r.update({"http":200,"count":j.get("count"),"exact":j.get("exact_match"),"dup":j.get("is_duplicate"),"partial":j.get("partial"),"n_results":len(j.get("results") or [])})
            print(f'OK  count={r["count"]} exact={r["exact"]} :: {r["title"][:65]}')
            break
        print("  ",resp.status_code, r["title"][:50]); time.sleep(4*(attempt+1))
    else:
        print("STILL FAILING ::", r["title"])
    time.sleep(1.2)
json.dump(res,open("output/majalah_kutilang_gdrive/dupe_check.json","w"),ensure_ascii=False,indent=1)
ok=[r for r in res if r["http"]==200]
print("\nfinal: 200 =",len(ok),"of",len(res))
print("exact duplicates:",sum(1 for r in ok if r["exact"]))
print("any results:",sum(1 for r in ok if (r["count"] or 0)>0))
