#!/usr/bin/env python3
"""Pass 2: fetch every detail page of the Komnas Perempuan library and record File Attachment links + metadata.
Resumable (append-only jsonl). Serial, polite."""
import re, json, time, os, html
import requests

B = 'https://perpustakaan.komnasperempuan.go.id'
UA = 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
OUT = 'output/komnas_perempuan_lib'
LOG = OUT + '/detail.jsonl'
S = requests.Session()
S.headers['User-Agent'] = UA


def clean(s):
    s = re.sub(r'<[^>]+>', ' ', s or '')
    return re.sub(r'\s+', ' ', html.unescape(s)).strip()


def parse(h, rid):
    rec = {'id': rid}
    t = re.search(r'<h2[^>]*itemprop="name"[^>]*>(.*?)</h2>', h, re.S) or re.search(r'<title>(.*?)</title>', h, re.S)
    rec['title'] = clean(t.group(1)) if t else ''
    auth = [clean(x) for x in re.findall(r'itemprop="author"[^>]*>(.*?)</(?:div|span|a)>', h, re.S)]
    rec['authors'] = [a for a in dict.fromkeys(auth) if a and a != '-']
    pubs = re.findall(r'itemprop="publisher"[^>]*>(.*?)</span>', h, re.S)
    pubs = [clean(x) for x in pubs]
    rec['place'] = pubs[0] if len(pubs) > 1 else ''
    rec['publisher'] = pubs[-1] if pubs else ''
    for key, pat in (('year', r'itemprop="datePublished"[^>]*>(.*?)</'), ('isbn', r'itemprop="isbn"[^>]*>(.*?)</'),
                     ('language', r'itemprop="inLanguage"[^>]*content="([^"]*)"')):
        m = re.search(pat, h, re.S)
        rec[key] = clean(m.group(1)) if m else ''
    seg = re.search(r'File Attachment</h5>(.*?)<h5', h, re.S)
    body = seg.group(1) if seg else ''
    rec['attach_html'] = re.sub(r'\s+', ' ', body).strip()[:500]
    rec['fids'] = list(dict.fromkeys(re.findall(r'fstream(?:-pdf)?&(?:amp;)?fid=(\d+)&(?:amp;)?bid=\d+', body or h)))
    rec['has_attachment'] = bool(rec['fids'])
    return rec


def main():
    ids = list(json.load(open(OUT + '/ids.json'))['ids'])
    done = set()
    if os.path.exists(LOG):
        for l in open(LOG):
            try:
                done.add(json.loads(l)['id'])
            except Exception:
                pass
    print('todo', len(ids) - len(done), 'of', len(ids), flush=True)
    n = 0
    with open(LOG, 'a') as f:
        for rid in ids:
            if rid in done:
                continue
            h = None
            for a in range(4):
                try:
                    r = S.get(f'{B}/index.php?p=show_detail&id={rid}', timeout=60)
                    if r.status_code == 200:
                        h = r.text
                        break
                except Exception:
                    pass
                time.sleep(3 + 3 * a)
            if h is None:
                print('FAILED', rid, flush=True)
                continue
            f.write(json.dumps(parse(h, rid), ensure_ascii=False) + '\n')
            f.flush()
            n += 1
            if n % 200 == 0:
                print('done', n, flush=True)
            time.sleep(0.35)
    print('finished', n, flush=True)


if __name__ == '__main__':
    main()
