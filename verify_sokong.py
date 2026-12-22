import collections
import html
import json
import re
import time
import unicodedata

import requests

ROOT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
OUT = ROOT + '/output/sokong'
BASE = 'https://pustaka.taratsa.id'
PUNCT = {'\u2018': "'", '\u2019': "'", '\u201c': '"', '\u201d': '"',
         '\u2013': '-', '\u2014': '-', '\u2026': '...', '\u00a0': ' '}


def norm(v):
    v = html.unescape(v or '')
    for a, b in PUNCT.items():
        v = v.replace(a, b)
    v = unicodedata.normalize('NFKD', v)
    v = ''.join(c for c in v if not unicodedata.combining(c))
    v = re.sub(r'[^0-9a-zA-Z]+', ' ', v)
    return re.sub(r'\s+', ' ', v).strip().lower()


def main():
    from upload_sea import load_cookies
    s = requests.Session()
    s.headers['User-Agent'] = 'Hermes-Upload/1.0'
    for n, v in load_cookies().items():
        s.cookies.set(n, v, domain='.taratsa.id')
        s.cookies.set(n, v, domain='pustaka.taratsa.id')

    rows = [json.loads(l) for l in open(OUT + '/upload_log.jsonl')]
    by_slug = collections.defaultdict(list)
    for r in rows:
        if r.get('book_id'):
            by_slug[r['slug']].append(int(r['book_id']))
    man = {r['slug']: r for r in json.load(open(OUT + '/manifest.json'))}

    out, broken = [], []
    for slug, ids in sorted(by_slug.items()):
        row = man[slug]
        for bid in sorted(ids):
            r = None
            for _ in range(4):
                r = s.get(f'{BASE}/book/{bid}/', timeout=60, allow_redirects=True)
                if r.status_code == 200:
                    break
                time.sleep(10)
            probs = []
            if r is None or r.status_code != 200:
                probs.append(f'http {r.status_code if r is not None else "none"}')
                url = ''
            else:
                t = r.text
                url = r.url
                tm = re.search(r'<h1[^>]*>(.*?)</h1>', t, re.S)
                title = html.unescape(re.sub(r'<[^>]+>', '', tm.group(1))).strip() if tm else ''
                if norm(title) != norm(row['title']):
                    probs.append(f'title {title!r}')
                au = re.findall(r'property="book:author" content="([^"]*)"', t)
                if not au or not all(norm(x) in norm(' '.join(au)) for x in re.split(r',|&', row['author']) if norm(x)):
                    probs.append(f'author {au!r}')
                pm = re.search(r'property="book:publisher" content="([^"]*)"', t)
                if not pm or norm(pm.group(1)) != norm(row['publisher']):
                    probs.append(f'publisher {pm.group(1) if pm else None!r}')
                rd = re.search(r'property="book:release_date" content="([^"]*)"', t)
                if not rd or rd.group(1) != row['date']:
                    probs.append(f'date {rd.group(1) if rd else None!r}')
                if 'pdf' not in re.findall(r'/read/\d+/([a-z0-9]+)', t):
                    probs.append('pdf missing')
                if row['source_url'] not in html.unescape(t):
                    probs.append('source missing')
            rec = {'slug': slug, 'book_id': bid, 'title': row['title'],
                   'status': 'ok' if not probs else 'broken', 'problems': probs, 'url': url,
                   'duplicate_group': len(ids) > 1}
            out.append(rec)
            if probs:
                broken.append(rec)
            print(f"{bid} {'ok    ' if not probs else 'BROKEN'} {row['title'][:42]:42} {probs}", flush=True)

    json.dump(out, open(OUT + '/verify.json', 'w'), ensure_ascii=False, indent=1)
    dupes = {k: v for k, v in by_slug.items() if len(v) > 1}
    print()
    print(f"checked {len(out)} records for {len(by_slug)} titles: "
          f"{sum(1 for x in out if x['status'] == 'ok')} ok, {len(broken)} broken")
    print('duplicate titles:', {man[k]['title']: v for k, v in dupes.items()})
    json.dump({man[k]['title']: v for k, v in dupes.items()},
              open(OUT + '/duplicates.json', 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
