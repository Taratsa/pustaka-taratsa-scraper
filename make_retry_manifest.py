"""Build a retry-only manifest from the onnocenter upload log.

Keeps rows whose LAST logged status is a failure that can be retried
without risking a duplicate: check_failed, check_transient, rejected,
unverified. Rows already uploaded or existing are excluded, so the retry
run only touches books that are not (known to be) on the site.
"""

import json

LOG = "output/onnocenter/upload_log.jsonl"
MANIFEST = "output/onnocenter/books_manifest.json"
OUT = "output/onnocenter/retry_manifest.json"
RETRY = {"check_failed", "check_transient", "rejected", "unverified"}

last = {}
with open(LOG, encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if line:
            r = json.loads(line)
            last[r["slug"]] = r

rows = json.load(open(MANIFEST, encoding="utf-8"))["books"]
import os
keep = [b for b in rows if last.get(os.path.basename(b["file_path"]), {}).get("status") in RETRY]
json.dump({"books": keep}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

from collections import Counter
print("total", len(rows), "retry", len(keep), dict(Counter(last[os.path.basename(b["file_path"])]["status"] for b in keep)))
