#!/usr/bin/env python3
"""Download Gallica (BnF) issue images via IIIF and build PDFs, for Pustaka Taratsa.

Route used: IIIF Image API URLs (no query string) from the public manifest.
Gallica robots.txt: Crawl-delay 5, Disallow /*? , Disallow /f1.* , Disallow /texteBrut.
We therefore use only /iiif/... paths with no query string, and sleep 5 s between
requests. No challenge pages are bypassed; if a challenge appears the run stops.

Resumable: existing page files and finished PDFs are skipped.
"""
import json, os, sys, time, hashlib
import requests, img2pdf
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, 'output', 'logosid_1998', 'gallica')
PLAN = os.path.join(ROOT, 'output', 'logosid_1998', 'gallica_upload_plan.json')
COOKIES = os.path.join(ROOT, 'output', 'logosid_1998', '.gallica_cookies.json')
LOG = os.path.join(OUT, 'download.log')
INDEX = os.path.join(OUT, 'index.json')
UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36')
DELAY = 5.0
MAXDIM = 4000
DPI = 200
LAYOUT = img2pdf.get_fixed_dpi_layout_fun((DPI, DPI))


def log(msg):
    line = f'{time.strftime("%Y-%m-%d %H:%M:%S")} {msg}'
    print(line, flush=True)
    with open(LOG, 'a') as f:
        f.write(line + '\n')


def session():
    s = requests.Session()
    s.headers.update({
        'User-Agent': UA,
        'Accept': 'image/avif,image/webp,image/apng,image/*,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9',
        'Referer': 'https://gallica.bnf.fr/',
    })
    ck = json.load(open(COOKIES))
    for k, v in ck.items():
        s.cookies.set(k, v, domain='.gallica.bnf.fr')
    return s


class Challenge(Exception):
    pass


class Transient(Exception):
    pass


def get(s, url, expect):
    r = s.get(url, timeout=120)
    ct = r.headers.get('content-type', '')
    if r.status_code in (403, 429) or (r.status_code == 200 and expect == 'json' and 'json' not in ct) \
            or (r.status_code == 200 and expect == 'image' and not ct.startswith('image/')):
        raise Challenge(f'HTTP {r.status_code} {url} ct={ct} head={r.content[:120]!r}')
    if r.status_code >= 500 or r.status_code != 200:
        raise Transient(f'HTTP {r.status_code} {url} ct={ct}')
    return r


def get_retry(s, url, expect, tries=5):
    """5xx and timeouts are server hiccups, not bot walls: back off and retry."""
    for i in range(tries):
        try:
            return get(s, url, expect)
        except Transient as e:
            wait = 10 * (i + 1)
            log(f'  transient ({i+1}/{tries}) {e} -> sleep {wait}s')
            time.sleep(wait)
    raise Transient(f'gave up after {tries} tries: {url}')


def build_pdf(ark, pages):
    pdf = os.path.join(OUT, ark, f'{ark}.pdf')
    if os.path.exists(pdf) and os.path.getsize(pdf) > 10000:
        return pdf, os.path.getsize(pdf)
    with open(pdf, 'wb') as f:
        f.write(img2pdf.convert(pages, layout_fun=LAYOUT))
    return pdf, os.path.getsize(pdf)


def main():
    os.makedirs(OUT, exist_ok=True)
    plan = json.load(open(PLAN))['records']
    only = sys.argv[1:] or None
    index = json.load(open(INDEX)) if os.path.exists(INDEX) else {}
    s = session()
    log(f'start arks={len(plan)} only={only}')

    for rec in plan:
        ark = rec['gallica_id']
        if only and ark not in only:
            continue
        d = os.path.join(OUT, ark)
        os.makedirs(d, exist_ok=True)
        man_f = os.path.join(d, 'manifest.json')
        try:
            if os.path.exists(man_f) and os.path.getsize(man_f) > 100:
                man = json.load(open(man_f))
            else:
                r = get_retry(s, f'https://gallica.bnf.fr/iiif/ark:/12148/{ark}/manifest.json', 'json')
                man = r.json()
                open(man_f, 'wb').write(r.content)
                time.sleep(DELAY)
            canvases = man['sequences'][0]['canvases']
            n = len(canvases)
            log(f'{ark} manifest ok pages={n}')

            pages, total = [], 0
            for i, cv in enumerate(canvases, 1):
                img = cv['images'][0]['resource']
                base = img['@id'].split('/full/')[0]          # .../f<N>
                url = f'{base}/full/!{MAXDIM},{MAXDIM}/0/native.jpg'
                pf = os.path.join(d, f'p{i:03d}.jpg')
                if os.path.exists(pf) and os.path.getsize(pf) > 5000:
                    pages.append(pf)
                    total += os.path.getsize(pf)
                    continue
                r = get_retry(s, url, 'image')
                open(pf, 'wb').write(r.content)
                pages.append(pf)
                total += len(r.content)
                if i % 10 == 0 or i == n:
                    log(f'{ark} page {i}/{n} {len(r.content)//1024}KB')
                time.sleep(DELAY)

            pdf, size = build_pdf(ark, pages)
            w, h = Image.open(pages[0]).size
            index[ark] = {
                'gallica_id': ark,
                'gallica_url': rec['gallica_url'],
                'logos_ids': rec['logos_ids'],
                'langka_title': rec['title'],
                'langka_date': rec.get('date'),
                'bnf_date': None,
                'rights_class': rec['rights_class'],
                'pages': n,
                'image_bytes': total,
                'pdf_bytes': size,
                'pdf_path': os.path.relpath(pdf, ROOT),
                'first_page_px': [w, h],
                'downloaded_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
            }
            json.dump(index, open(INDEX, 'w'), ensure_ascii=False, indent=2)
            log(f'{ark} PDF ok pages={n} {size/1048576:.1f}MB')
        except Challenge as e:
            log(f'{ark} STOP challenge/blocked: {e}')
            json.dump(index, open(INDEX, 'w'), ensure_ascii=False, indent=2)
            return 2
        except Exception as e:
            log(f'{ark} ERROR {type(e).__name__}: {e}')
            json.dump(index, open(INDEX, 'w'), ensure_ascii=False, indent=2)
            continue

    log(f'done arks={len(index)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
