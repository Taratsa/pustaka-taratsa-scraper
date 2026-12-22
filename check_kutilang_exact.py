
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
rows=[json.loads(l) for l in open("output/majalah_kutilang_gdrive/prepare_manifest.jsonl")]
out=[]
for r in rows:
    for attempt in range(4):
        resp=s.get(BASE+"/api/webhook/check",params={"title":r["title"],"format":"pdf"},timeout=60)
        if resp.status_code==200: break
        time.sleep(3*(attempt+1))
    j=resp.json() if resp.status_code==200 else {}
    out.append({"title":r["title"],"http":resp.status_code,"count":j.get("count"),
                "exact":j.get("exact_match"),"dup":j.get("is_duplicate"),
                "results":[(i.get("title"),i.get("url") or i.get("book_id"),i.get("formats")) for i in (j.get("results") or [])][:3]})
    time.sleep(0.8)
json.dump(out,open("output/majalah_kutilang_gdrive/dupe_check_exact.json","w"),ensure_ascii=False,indent=1)
print("200:",sum(1 for o in out if o["http"]==200),"of",len(out))
print("exact:",sum(1 for o in out if o["exact"]),"dup:",sum(1 for o in out if o["dup"]))
for o in out:
    if (o["count"] or 0)>0 or o["exact"]:
        print(o["title"],"=>",o["count"],o["exact"],o["results"])
