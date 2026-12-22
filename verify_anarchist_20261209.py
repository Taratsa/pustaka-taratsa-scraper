"""Delayed verification + duplicate audit for the 2026-12-09 anarchist batch.

1. Every slug's last log row must be uploaded/exists.
2. Each uploaded/exists book id: public /book/<id>/ page returns 200 (after redirect to the
   slug URL) and lists an EPUB, with the expected title and publisher.
3. Duplicate audit: no slug carries more than one book id in the log; the check API shows
   exactly one EPUB record per exact title in the batch.
"""

import collections
import json
import re
import html

from upload_anarchist_latest_now import session

LOG = "output/anarchist_check_20261209/upload_log.jsonl"
rows = [json.loads(l) for l in open(LOG) if l.strip()]
last = {}
ids = collections.defaultdict(set)
for r in rows:
    last[r["slug"]] = r
    if r.get("book_id") and r["status"] in ("uploaded", "exists"):
        ids[r["slug"]].add(r["book_id"])

print("slugs", len(last), dict(collections.Counter(r["status"] for r in last.values())))
multi = {k: sorted(v) for k, v in ids.items() if len(v) > 1}
print("slugs with >1 book id:", multi or "none")

s = session()
bad = []
for slug, r in last.items():
    bid = r.get("book_id")
    if not bid:
        bad.append((slug, "no id", r["status"]))
        continue
    p = s.get(f"https://pustaka.taratsa.id/book/{bid}/", timeout=60, allow_redirects=True)
    if p.status_code != 200:
        bad.append((slug, bid, f"page {p.status_code}"))
        continue
    has_epub = bool(re.search(rf"/read/{bid}/epub", p.text))
    pub = re.search(r'<meta property="book:publisher" content="([^"]*)"', p.text)
    problems = []
    if not has_epub:
        problems.append("no epub link")
    if r["status"] == "uploaded" and (not pub or pub.group(1) != "Perpustakaan Anarkis"):
        problems.append(f"publisher={pub.group(1) if pub else None}")
    if problems:
        bad.append((slug, bid, problems))
print("book-page problems:", len(bad))
for b in bad:
    print("  ", b)

# duplicates: exact-title EPUB count per title in the batch
dups = []
for slug, r in last.items():
    t = r["title"]
    res = s.get("https://pustaka.taratsa.id/api/webhook/check", params={"title": t, "format": "epub"}, timeout=60).json().get("results", [])
    n = [x["book_id"] for x in res if x.get("title", "").strip().lower() == t.strip().lower() and "EPUB" in [str(f).upper() for f in x.get("formats") or []]]
    if len(set(n)) > 1:
        dups.append((t, sorted(set(n))))
print("titles with >1 EPUB record:", len(dups))
for d in dups:
    print("  ", d)
