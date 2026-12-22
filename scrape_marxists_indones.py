#!/usr/bin/env python3
"""Walk marxists.org/indonesia/indones/index.htm -> entries + probe each target."""
import re, json, time, os, sys
import requests
from urllib.parse import urljoin

BASE = 'https://www.marxists.org/indonesia/indones/'
UA = 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
OUT = 'output/marxists_indones'
os.makedirs(OUT, exist_ok=True)
os.makedirs(OUT + '/pages', exist_ok=True)

s = requests.Session()
s.headers['User-Agent'] = UA


def get(url, tries=3, timeout=60):
    for i in range(tries):
        try:
            r = s.get(url, timeout=timeout)
            return r
        except Exception as e:
            print('  retry', i, url, type(e).__name__, flush=True)
            time.sleep(3 + i * 3)
    return None


def parse_index(html):
    """Rows: year (rowspan) | month | <a href>title</a>, author. Rows under a
    rowspan carry only 2 cells, so locate the anchor cell rather than assume 3."""
    rows = re.findall(r'<TR[^>]*>(.*?)</TR>', html, re.S | re.I)
    entries = []
    cur_year = ''
    for row in rows:
        cells = re.findall(r'<TD[^>]*>(.*?)</TD>', row, re.S | re.I)
        if not cells:
            continue

        def txt(c):
            c = re.sub(r'<[^>]+>', ' ', c)
            c = c.replace('&nbsp;', ' ').replace('&amp;', '&')
            return re.sub(r'\s+', ' ', c).strip()

        body_idx = None
        for i, c in enumerate(cells):
            if re.search(r'<a[^>]+href=', c, re.I):
                body_idx = i
                break
        if body_idx is None:
            continue
        body = cells[body_idx]
        # year: any earlier cell that is exactly a 4-digit year
        for c in cells[:body_idx]:
            t = txt(c)
            if re.fullmatch(r'(1[89]|20)\d\d', t):
                cur_year = t
        # month: the cell immediately before the body, unless it is the year
        month = ''
        if body_idx >= 1:
            t = txt(cells[body_idx - 1])
            if t and not re.fullmatch(r'(1[89]|20)\d\d', t):
                month = t
        m = re.search(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', body, re.S | re.I)
        if not m:
            continue
        href = m.group(1)
        title = re.sub(r'<[^>]+>', '', m.group(2))
        title = re.sub(r'\s+', ' ', title.replace('&nbsp;', ' ')).strip()
        after = body[m.end():]
        after_txt = txt(after)
        author = after_txt.lstrip(',').strip()
        # trailing notes in parentheses
        note = ''
        if author.startswith('('):
            note = author
            author = ''
        entries.append({'year': cur_year, 'month': month, 'title': title,
                        'href': href, 'author': author, 'note': note,
                        'url': urljoin(BASE, href)})
    return entries


def main():
    idx = get(BASE + 'index.htm')
    html = idx.content.decode('iso-8859-1', 'replace')
    open(OUT + '/index.html', 'w', encoding='utf-8').write(html)
    entries = parse_index(html)
    # dedupe by url+title
    seen = set()
    uniq = []
    for e in entries:
        k = (e['url'], e['title'])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(e)
    print('parsed entries:', len(uniq), flush=True)

    for i, e in enumerate(uniq):
        r = get(e['url'])
        if r is None:
            e['kind'] = 'fetch-error'
            print(i, e['title'][:50], 'FETCH-ERROR', flush=True)
            continue
        ct = r.headers.get('Content-Type', '')
        e['http'] = r.status_code
        e['ctype'] = ct
        if r.status_code != 200:
            e['kind'] = 'http-%d' % r.status_code
        elif r.content[:4] == b'%PDF':
            e['kind'] = 'pdf'
            e['bytes'] = len(r.content)
        elif e['url'].lower().endswith(('.htm', '.html')) or 'html' in ct:
            body = r.content.decode('iso-8859-1', 'replace')
            # find epub / pdf links inside
            e['epub_links'] = [urljoin(e['url'], h) for h in re.findall(r'href="([^"]+\.epub)"', body, re.I)]
            e['pdf_links'] = [urljoin(e['url'], h) for h in re.findall(r'href="([^"]+\.pdf)"', body, re.I)]
            # is it a collection index? count in-page chapter links
            e['kind'] = 'html'
            e['bytes'] = len(r.content)
            # save for later
            fn = re.sub(r'[^A-Za-z0-9._-]', '_', e['url'].split('/indonesia/indones/')[-1])[:120]
            open(f'{OUT}/pages/{fn}', 'wb').write(r.content)
            e['saved'] = f'{OUT}/pages/{fn}'
        else:
            e['kind'] = 'other:' + ct
        print(i, e['kind'], '|', e['title'][:55], '|', (e['author'] or '')[:25], flush=True)
        time.sleep(1.2)

    json.dump(uniq, open(OUT + '/entries.json', 'w'), ensure_ascii=False, indent=1)
    from collections import Counter
    print('KINDS', Counter(e.get('kind') for e in uniq))


if __name__ == '__main__':
    main()
