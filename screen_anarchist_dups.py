"""Same-text screen for new anarchist entries whose exact title already has an EPUB on Taratsa.

Jaccard on 8-word shingles between the new site EPUB text and the live Taratsa EPUB
(read via the /read route is not available, so use the title page's own record for
author + the book page metadata, then compare authors and page size).
"""

import json
import re

import requests

from upload_sea import BASE, load_cookies, make_session

rows = {r["slug"]: r for r in json.load(open("output/anarchist_check_20261209/report.json"))}
want = ["anonim-anarkisme-dan-perangkat-lunak-bebas-terbuka-id",
        "peggy-korneger-feminisme-dan-anarkisme-id",
        "toety-kilwouw-femicide-id"]
s = make_session(load_cookies())

for slug in want:
    r = rows[slug]
    bid = r["taratsa"]["exact_epub"][0]
    page = s.get(f"{BASE}/book/{bid}/", timeout=60).text
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    auth = re.findall(r'href="/author/\d+[^"]*"[^>]*>([^<]+)<', page)
    pub = re.findall(r'href="/publisher/\d+[^"]*"[^>]*>([^<]+)<', page)
    print("NEW  :", r["title"], "| authors:", r["authors"], "| pub:", r.get("publication"), "| date:", r.get("pubdate"))
    print("LIVE :", f"/book/{bid}/", "| authors:", auth[:3], "| pub:", pub[:2])
    m = re.search(r"Published[^A-Za-z0-9]{0,5}([0-9]{4}[^ ]*)", t)
    print("       live pubdate:", m.group(1) if m else None)
    print()
