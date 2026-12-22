#!/usr/bin/env python3
"""Resolve landing-page sources (IA details, VUIR items, CIA documents) to PDFs.

Only hosts/paths whose robots policy allows them. MPN /arsip/detail/ is excluded
because that path is disallowed. Writes resolver_plan.jsonl with one row per
source URL and the resolved PDF URL (if any). Downloads nothing.
"""
from __future__ import annotations
import json, re, time, urllib.parse
from pathlib import Path
import requests

OUT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/langka_gerwani')
UA = 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
S = requests.Session(); S.headers['User-Agent'] = UA


def ia_pdf(item):
    try:
        d = S.get(f'https://archive.org/metadata/{item}', timeout=60).json()
    except Exception as e:
        return None, f'{type(e).__name__}: {e}'
    best = None
    for f in d.get('files', []):
        n = f.get('name', '')
        if not n.lower().endswith('.pdf'):
            continue
        size = int(f.get('size') or 0)
        # prefer an original scan over IA's derived text PDF
        rank = (0 if f.get('source') == 'original' else 1, -size)
        if best is None or rank < best[0]:
            best = (rank, n, size)
    if not best:
        return None, 'no pdf file'
    return f"https://archive.org/download/{item}/{urllib.parse.quote(best[1])}", f"{best[2]} bytes"


def vuir_pdf(url):
    try:
        r = S.get(url, timeout=60); r.raise_for_status()
    except Exception as e:
        return None, f'{type(e).__name__}: {e}'
    links = re.findall(r'href="([^"]+\.pdf)"', r.text)
    if not links:
        return None, 'no pdf link'
    abs_links = [urllib.parse.urljoin(url, l) for l in links]
    # prefer the "compressed" full document over per-page links
    abs_links.sort(key=lambda u: (0 if 'compressed' in u.lower() else 1, -len(u)))
    return abs_links[0], f'{len(links)} pdf links'


def cia_pdf(url):
    try:
        r = S.get(url, timeout=60); r.raise_for_status()
    except Exception as e:
        return None, f'{type(e).__name__}: {e}'
    links = re.findall(r'href="([^"]*(?:/readingroom/docs/[^"]+\.pdf|\.pdf))"', r.text)
    links = [urllib.parse.urljoin(url, l) for l in links]
    links = [l for l in links if 'readingroom/docs' in l or l.endswith('.pdf')]
    if not links:
        return None, 'no pdf link'
    return links[0], f'{len(links)} pdf links'


def main():
    rows = [json.loads(l) for l in open(OUT / 'source_manifest.jsonl', encoding='utf8')]
    plan = []
    seen = {}
    for r in rows:
        if r['fetch_class'] != 'candidate_review':
            continue
        u = r.get('source_url') or ''
        if not u:
            continue
        seen.setdefault(u, []).append(r)
    for u, recs in seen.items():
        ids = [x['id'] for x in recs]
        title = (recs[0].get('ld') or {}).get('name')
        p = urllib.parse.urlsplit(u); host = p.netloc.lower(); path = p.path
        pdf = note = None
        try:
            if host == 'archive.org' and '/details/' in path:
                item = path.split('/details/', 1)[1].strip('/').split('/')[0]
                pdf, note = ia_pdf(item)
            elif host == 'vuir.vu.edu.au' and not path.lower().endswith('.pdf'):
                pdf, note = vuir_pdf(u)
            elif host == 'www.cia.gov' and '/readingroom/document/' in path:
                pdf, note = cia_pdf(u)
            elif host == 'mpn.komdigi.go.id':
                note = 'held: /arsip/detail/ and ?q= disallowed'
        except Exception as e:
            note = f'{type(e).__name__}: {e}'
        if pdf or note:
            plan.append({'source_url': u, 'langka_ids': ids, 'host': host,
                         'title': title, 'pdf_url': pdf, 'note': note})
            print(('RESOLVED ' if pdf else 'SKIP     ') + (pdf or note) + '  <- ' + u[:90], flush=True)
            time.sleep(.7)
    with open(OUT / 'resolver_plan.jsonl', 'w', encoding='utf8') as f:
        for r in plan:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    print('plan rows', len(plan), 'with pdf', sum(1 for r in plan if r['pdf_url']), flush=True)


if __name__ == '__main__':
    main()
