#!/usr/bin/env python3
"""Pre-upload duplicate audit for a scraped corpus, no auth required.

Public book pages and /search are enough to answer "is this title already
in old-pustaka?". Prints a per-item verdict and writes a JSON report.

Design notes (learned the hard way, 2026-10-19):
  * Never match on full-title string ratio. This library is full of
    "Title: Subtitle" variants and punctuation drift ("H.B." vs "H. B."),
    which made a 0.7 cutoff report 14 false "MISSING" results.
  * Search by the longest distinctive token, then confirm by comparing
    normalised token sets — subtitle variants then match naturally.
  * Compare FORMAT too: an exact title whose only copies lack our format
    is a legitimate upload (format addition), not a duplicate.
  * A deleted record's page serves the generic listing (~68KB, no /read/
    links), so "exists" means "page carries /read/<id>/<fmt>".
"""
from __future__ import annotations

import argparse
import html as h
import json
import os
import re
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from upload_sea import BASE, load_cookies, make_session  # noqa: E402

STOP = {
    "the", "and", "for", "yang", "dan", "dengan", "dari", "untuk", "pada",
    "dalam", "atau", "ini", "itu", "sebuah", "oleh", "tentang", "serta",
}


def strip_tags(raw: str) -> str:
    txt = h.unescape(re.sub(r"<[^>]+>", "", raw))
    return re.sub(r"\s+", " ", txt).replace("\xa0", " ").strip()


def tokens(text: str) -> set:
    norm = re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower().replace("\xa0", " "))
    return {t for t in norm.split() if len(t) > 2 and t not in STOP}


def numbers(text: str) -> set:
    """Series/issue numbers ('Amor Fati #1' vs '#3') must never be ignored."""
    return set(re.findall(r"\d+", text or ""))


def search(session, query: str):
    url = f"{BASE}/search?query={urllib.parse.quote(query)}"
    resp = session.get(url, timeout=30)
    out, seen = [], set()
    for m in re.finditer(r'href="(/book/(\d+)/?)"[^>]*>(.*?)</a>', resp.text, re.S):
        bid, title = int(m.group(2)), strip_tags(m.group(3))
        if bid not in seen and len(title) > 2:
            seen.add(bid)
            out.append((bid, title))
    return out


def page_formats(session, bid: int):
    try:
        resp = session.get(f"{BASE}/book/{bid}/", timeout=30)
    except Exception:
        return set()
    return set(re.findall(r"/read/\d+/([a-z0-9]+)", resp.text))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--books-json", required=True)
    ap.add_argument("--want-format", default="pdf")
    ap.add_argument("--report", default="dup_audit.json")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--sleep", type=float, default=0.15)
    args = ap.parse_args()

    data = json.load(open(args.books_json, encoding="utf-8"))
    rows = data.get("books", data) if isinstance(data, dict) else data
    if isinstance(rows, dict):
        rows = rows.get("list") or rows.get("data") or []
    if args.limit:
        rows = rows[: args.limit]

    session = make_session(load_cookies())
    report = []
    for i, row in enumerate(rows, 1):
        title = (row.get("title") or "").strip()
        creator = (row.get("creator") or "").strip()
        if not title:
            report.append({"title": "", "verdict": "no-title",
                           "identifier": row.get("archive_identifier")})
            continue

        toks = tokens(title)
        probe = max(toks, key=len) if toks else title[:14]
        hits = search(session, probe)
        want = tokens(title)

        want_nums = numbers(title)
        same_work = []
        for bid, cand in hits:
            ctoks = tokens(cand)
            if not ctoks:
                continue
            inter = want & ctoks
            if not inter:
                continue
            # Issue numbers disambiguate series items; if both sides carry
            # numbers and none match, they are different issues (an "Amor
            # Fati #1" is not "Amor Fati #3").
            cand_nums = numbers(cand)
            if want_nums and cand_nums and not (want_nums & cand_nums):
                continue
            # Score against BOTH lengths so a short title embedded in a
            # longer different work ("Amor Fati" inside "Kosa Asmaraloka
            # Kontra Amor Fati") does not score 1.0 as a subset match.
            overlap = len(inter) / max(len(want), len(ctoks))
            strong_token = max((len(t) for t in inter), default=0) >= 6
            if overlap >= 0.55 and (len(inter) >= 2 or strong_token):
                same_work.append((bid, cand, round(overlap, 2)))

        verdict = "unique"
        detail = []
        if same_work:
            same_work.sort(key=lambda x: -x[2])
            detail = [
                {"book_id": b, "title": c, "overlap": o,
                 "formats": sorted(page_formats(session, b))}
                for b, c, o in same_work[:4]
            ]
            # Decide on the union of ALL same-work matches: a title that
            # carries our format in any copy is a duplicate, even when the
            # best-overlap match happens to be a format-less record.
            seen_formats = set()
            for m in detail:
                seen_formats.update(m["formats"])
            verdict = (
                "duplicate"
                if args.want_format in seen_formats
                else "format-addition"
            )

        report.append({
            "title": title,
            "creator": creator,
            "identifier": row.get("archive_identifier"),
            "probe": probe,
            "verdict": verdict,
            "matches": detail,
        })
        print(f"[{i}/{len(rows)}] {verdict:<15} {title[:62]}")
        for m in detail[:2]:
            print(f"      {m['overlap']} /book/{m['book_id']}/ {m['title'][:52]!r} {m['formats']}")
        time.sleep(args.sleep)

    counts = {}
    for r in report:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    json.dump(report, open(args.report, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("\n=== summary ===")
    for k, v in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"  {k:<16} {v}")
    print(f"report: {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
