
import json, requests
from pathlib import Path
p = Path.home()/".hermes/skills/productivity/pustaka-taratsa-upload/cookies.env"
ck = {}
for line in p.read_text().splitlines():
    if "=" in line and not line.lstrip().startswith("#"):
        k,v = line.split("=",1); ck[k.strip()]=v.strip()
s = requests.Session(); s.headers["User-Agent"]="Hermes-Upload/1.0"
for k,v in ck.items():
    s.cookies.set(k,v,domain=".taratsa.id"); s.cookies.set(k,v,domain="pustaka.taratsa.id")
r = s.get("https://pustaka.taratsa.id/api/webhook/check", params={"title":"Kutilang Tahun Ke-IV No. 13, 15 Juli 1964","format":"pdf"}, timeout=60)
print(r.status_code, r.text[:600])
