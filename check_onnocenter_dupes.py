"""Spot-check a sample of uploaded OnnoWiki titles for same-format duplicates.

check() gives per-book exact_match/has_format. Two or more exact_match books
that each already carry the EPUB means the same file landed twice.
"""

import json
import random
import re

from upload_sea import check, load_cookies, make_session

LOG = "output/onnocenter/upload_log.jsonl"
N = 60

last = {}
for line in open(LOG):
    line = line.strip()
    if line:
        r = json.loads(line)
        last[r["slug"]] = r

uploaded = [(k, v) for k, v in last.items() if v["status"] in ("uploaded", "exists") and v.get("title")]
random.seed(7)
sample = random.sample(uploaded, min(N, len(uploaded)))

s = make_session(load_cookies())
dups, missing, errors = [], [], []
for slug, rec in sample:
    title = rec["title"]
    if ".htaccess" in title:
        continue
    try:
        data = check(s, title, "epub")
    except Exception as e:
        errors.append((title, str(e)[:50]))
        continue
    def norm(x):
        return " ".join(re.sub(r"[^a-z0-9 ]", " ", x.lower()).split())
    hits = {r["book_id"] for r in data.get("results") or []
            if norm(r.get("title", "")) == norm(title) and r.get("has_format")}
    mine = None
    m = re.search(r"/book/(\d+)", rec.get("location") or "")
    if m:
        mine = int(m.group(1))
    if len(hits) > 1:
        dups.append((title, sorted(hits)))
    elif not hits:
        missing.append(title)

print(f"sampled {len(sample)}  duplicates {len(dups)}  not-found {len(missing)}  errors {len(errors)}")
for d in dups:
    print("  DUP", d)
for m in missing:
    print("  NOT FOUND", m)
for e in errors:
    print("  ERR", e)
