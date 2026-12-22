#!/usr/bin/env python3
"""Komnas Perempuan library (SLiMS): enumerate all records, then check each detail page for a File Attachment."""
import re, json, time, os, sys
import requests

B = 'https://perpustakaan.komnasperempuan.go.id'
UA = 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
OUT = 'output/komnas_perempuan_lib'
os.makedirs(OUT, exist_ok=True)
S = requests.Session()
S.headers['User-Agent'] = UA


def get(url, tries=4):
    for i in range(tries):
        try:
            r = S.get(url, timeout=60)
            if r.status_code == 200:
                return r.text
        except Exception as e:
            print('  retry', i, type(e).__name__, url[-50:], flush=True)
        time.sleep(3 + 3 * i)
    return None


def list_ids():
    ids = {}
    p = 1
    total = None
    while True:
        h = get(f'{B}/index.php?search=Search&page={p}')
        if h is None:
            print('list page', p, 'FAILED', flush=True)
            break
        if total is None:
            m = re.search(r'Found\s*<strong>(\d+)</strong>', h)
            total = int(m.group(1)) if m else None
            print('site total:', total, flush=True)
        found = re.findall(r'p=show_detail(?:&amp;|&)id=(\d+)', h)
        new = [i for i in dict.fromkeys(found) if i not in ids]
        for i in new:
            ids[i] = p
        if not found:
            break
        if p % 25 == 0:
            print(f'  page {p}: {len(ids)} ids', flush=True)
        # stop when the pager has no further page
        mx = max([int(x) for x in re.findall(r'page=(\d+)', h)] or [p])
        if p >= mx and p > 1:
            # the last page shows the highest; keep going until empty or no new
            if not new:
                break
        p += 1
        if p > 400:
            break
        time.sleep(1.0)
    return ids, total


def main():
    ids, total = list_ids()
    json.dump({'total': total, 'ids': ids}, open(OUT + '/ids.json', 'w'), indent=0)
    print('collected ids:', len(ids), 'of site total', total, flush=True)


if __name__ == '__main__':
    main()
