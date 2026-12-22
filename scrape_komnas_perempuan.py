#!/usr/bin/env python3
"""Komnas Perempuan Laporan Pemantauan HAM: metadata catalogue (no PDF downloads).

Reads detail_urls.txt, fetches each page politely, and records what the page states:
title, description, listing date, and the file-manager PDF links. Missing fields are
left empty and listed in metadata_gaps. No licence is assumed.
"""
import html, json, os, re, sys, time, urllib.request

WS = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
OUT = os.path.join(WS, 'output', 'komnas_perempuan')
UA = 'Mozilla/5.0'
urls = [u.strip() for u in open(os.path.join(OUT, 'detail_urls.txt')) if u.strip()]


def get(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode('utf-8', errors='replace')


def text(s):
    s = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', s, flags=re.S | re.I)
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', s)).split())


def meta(t, name):
    m = re.search(r'<meta name="%s" content="([^"]*)"' % re.escape(name), t, re.I)
    return html.unescape(m.group(1)).strip() if m else ''


def parse(url, page):
    h1 = re.search(r'<h1[^>]*>(.*?)</h1>', page, re.S | re.I)
    title = text(h1.group(1)) if h1 else meta(page, 'title')
    if not title:
        m = re.search(r'<title>(.*?)</title>', page, re.S | re.I)
        title = text(m.group(1)) if m else ''
    desc = meta(page, 'description')
    body = text(page)
    date = ''
    m = re.search(r'(\d{2}-[A-Za-z]{3}-\d{4})', body)  # e.g. 21-Mei-2026 pattern from listing
    if m:
        date = m.group(1)
    pdfs = []
    for href in re.findall(r'href="([^"]+)"', page):
        h = html.unescape(href)
        if 'file-manager' in h or re.search(r'\.pdf(\?|$)', h, re.I):
            pdfs.append(h)
    pdfs = list(dict.fromkeys(pdfs))
    rec = {
        'url': url,
        'title': title,
        'description': desc[:1000],
        'date_text': date,
        'pdf_links': pdfs,
        'has_pdf': bool(pdfs),
        'licence_found': bool(re.search(r'creative commons|lisensi|license', body, re.I)),
    }
    gaps = [k for k in ('title', 'description', 'date_text') if not rec[k]]
    if not pdfs:
        gaps.append('pdf_links')
    rec['metadata_gaps'] = gaps
    return rec


def main():
    records, failures = [], []
    for i, u in enumerate(urls, 1):
        try:
            records.append(parse(u, get(u)))
        except Exception as e:
            failures.append({'url': u, 'error': str(e)[:160]})
        if i % 10 == 0:
            print(f'{i}/{len(urls)}', flush=True)
        time.sleep(1.0)
    json.dump({'source': 'https://komnasperempuan.go.id/pencarian/laporan-pemantauan-ham',
               'count': len(records), 'failures': failures, 'records': records},
              open(os.path.join(OUT, 'records.json'), 'w'), ensure_ascii=False, indent=1)
    print('done', len(records), 'records,', len(failures), 'failures', flush=True)


if __name__ == '__main__':
    main()
