#!/usr/bin/env python3
"""Build the queue of KB/Delpher issues cited by Langka source URLs that the
earlier Gerwani Delpher run never fetched, then check each against Pustaka.

Operator instruction: no Langka ID goes into anything uploaded. The Langka ids
are kept ONLY in this local queue for provenance and are never read by the
uploader.

Dedupe (before any download): authenticated /api/webhook/check on the exact
"<Publication>, <YYYY-MM-DD>" title, the same title scheme the earlier Delpher
upload used, so a hit means the issue is probably already held.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

import requests

OUT = Path("output/langka_kb")
OUT.mkdir(parents=True, exist_ok=True)
QUEUE = OUT / "queue.jsonl"
DEDUPE = OUT / "dedupe.jsonl"
BASE = "https://pustaka.taratsa.id"

MONTHS = {"januari": 1, "februari": 2, "maret": 3, "april": 4, "mei": 5, "juni": 6,
          "juli": 7, "agustus": 8, "september": 9, "oktober": 10, "november": 11,
          "desember": 12}


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


def issue_of(url: str) -> str | None:
    m = re.search(r"[?&](?:identifier|urn)=([^&]+)", url or "")
    return re.sub(r":(a|p|c|v)\d+$", "", m.group(1)) if m else None


def iso_from(kv_date: str, ld_date: str) -> str:
    if re.match(r"^\d{4}-\d{2}-\d{2}$", ld_date or ""):
        return ld_date
    m = re.match(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", kv_date or "")
    if m and m.group(2).lower() in MONTHS:
        return f"{int(m.group(3)):04d}-{MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    m = re.match(r"^(\d{4})$", (kv_date or ld_date or "")[:4])
    return f"{m.group(1)}-01-01" if m else ""


def build_queue() -> list[dict]:
    wanted = {i for i, _ in json.load(open("output/langka_similar/kb_new_issues.json"))}
    grouped: dict[str, list[dict]] = defaultdict(list)
    for f in ("output/langka_colonial/detail.jsonl", "output/langka_gerwani/detail.jsonl"):
        for line in open(f, encoding="utf-8"):
            row = json.loads(line)
            url = row.get("source_url") or ""
            if "resolver.kb.nl" not in url and "delpher.nl" not in url:
                continue
            iss = issue_of(url)
            if iss in wanted:
                grouped[iss].append(row)
    queue = []
    for iss, rows in sorted(grouped.items()):
        kv = rows[0].get("kv") or {}
        ld = rows[0].get("ld") or {}
        part = ld.get("isPartOf")
        publication = kv.get("Terbitan") or (part.get("name") if isinstance(part, dict) else "") or ""
        isos = sorted({iso_from((r.get("kv") or {}).get("Tanggal", ""),
                                str((r.get("ld") or {}).get("datePublished") or "")) for r in rows} - {""})
        queue.append({
            "issue": iss,
            "collection": iss.split(":")[0],
            "publication": publication.strip(),
            "dates": isos,
            "n_refs": len(rows),
            "langka_ids": [r.get("id") for r in rows],   # provenance only
        })
    return queue


def base_title(row: dict) -> str:
    pub = re.sub(r"\s+", " ", row.get("publication") or "").strip()
    iso = (row.get("dates") or [""])[0]
    if pub and iso:
        return f"{pub}, {iso}"
    return pub or row["issue"]


def session() -> requests.Session:
    spec = importlib.util.spec_from_file_location(
        "upload_helper", "/home/xx/data/apps/marxists-upload/upload_marxists.py")
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    s = requests.Session()
    s.headers["User-Agent"] = "Hermes-Upload/1.0"
    for key in ("cf_clearance", "session", "remember_token"):
        value = helper.ENV.get(key)
        if value:
            s.cookies.set(key, value, domain=".taratsa.id")
            if key != "cf_clearance":
                s.cookies.set(key, value, domain="pustaka.taratsa.id")
    return s


def main() -> None:
    queue = build_queue()
    with QUEUE.open("w", encoding="utf-8") as fh:
        for row in queue:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    log(f"queue={len(queue)} issues")
    done: dict[str, dict] = {}
    if DEDUPE.exists():
        for line in DEDUPE.open(encoding="utf-8"):
            r = json.loads(line)
            done[r["issue"]] = r
    s = session()
    n = 0
    for row in queue:
        if done.get(row["issue"], {}).get("check") in ("new", "dup"):
            continue
        title = base_title(row)
        rec = {"issue": row["issue"], "title": title}
        try:
            r = s.get(f"{BASE}/api/webhook/check", params={"title": title, "format": "pdf"}, timeout=90)
            if r.status_code != 200:
                rec["check"] = f"http_{r.status_code}"
            else:
                hits = [x for x in r.json().get("results", [])
                        if x.get("exact_match") and x.get("has_format")]
                if hits:
                    rec.update(check="dup", book=str(hits[0].get("book_id")))
                else:
                    rec["check"] = "new"
        except Exception as exc:
            rec["check"] = f"error:{type(exc).__name__}"
        done[row["issue"]] = rec
        n += 1
        if n % 100 == 0:
            with DEDUPE.open("w", encoding="utf-8") as fh:
                for v in done.values():
                    fh.write(json.dumps(v, ensure_ascii=False) + "\n")
            from collections import Counter
            log(f"{n} checked {Counter(v['check'] for v in done.values())}")
        time.sleep(0.25)
    with DEDUPE.open("w", encoding="utf-8") as fh:
        for v in done.values():
            fh.write(json.dumps(v, ensure_ascii=False) + "\n")
    from collections import Counter
    log("done " + str(Counter(v["check"] for v in done.values())))


if __name__ == "__main__":
    main()
