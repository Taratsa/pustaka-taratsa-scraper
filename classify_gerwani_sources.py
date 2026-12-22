#!/usr/bin/env python3
"""Classify Gerwani Langka source URLs before fetching any originals.

Fetches only each source host's robots.txt, then writes a per-record source
manifest. It deliberately does not probe detail/file URLs.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent
OUT = ROOT / "output" / "langka_gerwani"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"
ROBOTS_DELAY = 1.0

# Known policies established from prior robots checks or this run. These are
# policy labels, not permission to fetch a file; source robots text is stored.
KNOWN = {
    "resolver.kb.nl": "blocked_robots",
    "www.delpher.nl": "blocked_robots",
    "trove.nla.gov.au": "api_only",
    "nla.gov.au": "api_only",
    "paperspast.natlib.govt.nz": "blocked_interstitial",
    "www.e-newspaperarchives.ch": "robots_unavailable",
    "gallica.bnf.fr": "iiif_only_public_records",
    "mpn.komdigi.go.id": "open_sheet_only",
    "pustaka.taratsa.id": "existing_catalogue",
    "archive.org": "open_item_route",
    "www.marxists.org": "open_crawl_delay",
    "vuir.vu.edu.au": "open_item_route",
    "ypkp1965.org": "open_html",
}


def fetch_robots(host: str) -> dict:
    url = f"https://{host}/robots.txt"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read(100_000).decode("utf-8", "replace")
            return {
                "url": url,
                "status": r.status,
                "content_type": r.headers.get("content-type"),
                "body": body,
                "error": None,
            }
    except urllib.error.HTTPError as e:
        try:
            body = e.read(20_000).decode("utf-8", "replace")
        except Exception:
            body = ""
        return {"url": url, "status": e.code, "content_type": None, "body": body, "error": str(e)}
    except Exception as e:
        return {"url": url, "status": None, "content_type": None, "body": "", "error": f"{type(e).__name__}: {e}"}


def wildcard_policy(body: str) -> dict:
    """Extract a conservative summary of the User-agent: * group."""
    groups = []
    current = None
    for raw in body.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        k, v = [x.strip() for x in line.split(":", 1)]
        kl = k.lower()
        if kl == "user-agent":
            current = {"agents": [v], "disallow": [], "allow": [], "crawl_delay": None}
            groups.append(current)
        elif current is not None and kl == "disallow":
            current["disallow"].append(v)
        elif current is not None and kl == "allow":
            current["allow"].append(v)
        elif current is not None and kl == "crawl-delay":
            current["crawl_delay"] = v
    star = [g for g in groups if "*" in g["agents"]]
    if not star:
        return {"groups_star": [], "effective_star_disallow": None}
    # RFC group semantics are messy in real robots files. Preserve all star
    # groups and flag any broad block; don't silently pick one.
    broad = any("/" in d and d.strip() == "/" for g in star for d in g["disallow"])
    return {"groups_star": star, "effective_star_disallow": "/" if broad else None}


def classify(host: str, robots: dict) -> str:
    if host in KNOWN:
        return KNOWN[host]
    status = robots.get("status")
    body = robots.get("body", "")
    if status == 200:
        p = wildcard_policy(body)
        if p.get("effective_star_disallow") == "/":
            return "blocked_robots"
        return "robots_review"
    return "robots_unavailable"


def main() -> None:
    detail = []
    with open(OUT / "detail.jsonl", encoding="utf-8") as f:
        for line in f:
            try:
                detail.append(json.loads(line))
            except Exception:
                pass
    hosts = sorted({urllib.parse.urlsplit(r.get("source_url") or "").netloc.lower()
                    for r in detail if r.get("source_url")})
    robots = {}
    for i, host in enumerate(hosts, 1):
        print(f"robots {i}/{len(hosts)} {host}", flush=True)
        robots[host] = fetch_robots(host)
        time.sleep(ROBOTS_DELAY)
    for host, r in robots.items():
        r["policy"] = classify(host, r)
        r["summary"] = wildcard_policy(r.get("body", ""))
    json.dump(robots, open(OUT / "robots.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    rows = []
    for r in detail:
        u = r.get("source_url") or ""
        host = urllib.parse.urlsplit(u).netloc.lower() if u else ""
        policy = robots.get(host, {}).get("policy") if host else "no_source_url"
        if host in {"pustaka.taratsa.id", "old-pustaka.taratsa.id"}:
            fetch_class = "dedupe_existing"
        elif not u:
            fetch_class = "no_source_url"
        elif policy in {"blocked_robots", "blocked_interstitial", "robots_unavailable"}:
            fetch_class = "hold_source_policy"
        elif policy == "api_only":
            fetch_class = "hold_api_required"
        elif policy == "existing_catalogue":
            fetch_class = "dedupe_existing"
        else:
            fetch_class = "candidate_review"
        row = dict(r)
        row.update({"source_host": host or None, "robots_policy": policy, "fetch_class": fetch_class})
        rows.append(row)
    with open(OUT / "source_manifest.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    counts = Counter((r["fetch_class"], r["source_host"] or "") for r in rows)
    print("records", len(rows), "hosts", len(hosts), flush=True)
    for (fc, host), n in sorted(counts.items()):
        print(f"{fc:24} {n:5} {host}", flush=True)


if __name__ == "__main__":
    main()
