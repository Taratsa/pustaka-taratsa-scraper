#!/usr/bin/env python3
"""Rebuild LPM Kavling 10 AnyFlip publications as PDFs from their page images.

Source route: the viewer's public page images (files/large/*.webp), listed in
mobile/javascript/config.js. This is a rendering of the viewer, not the
publisher's own PDF; every description says so. Pages are re-encoded to JPEG
(the "compress" step) and wrapped with img2pdf; page count is asserted equal to
the viewer's pageCount.

Resumable: images cached under downloads/<key>/, ledger rows are append-only.
Serial, polite (0.4 s between images). No upload happens here.
"""
from __future__ import annotations
import argparse, hashlib, html, io, json, re, sys, time, unicodedata
from pathlib import Path

import img2pdf
import requests
from PIL import Image
from pypdf import PdfReader

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pdf_metadata_embed import embed_pdf_metadata  # noqa: E402

ROOT = Path(__file__).resolve().parent / 'output/lpmkavling10'
DL = ROOT / 'downloads'; PREP = ROOT / 'prepared'
MANIFEST = ROOT / 'source_manifest_v2.json'
RAW = ROOT / 'wp-posts-category-1.json'
LEDGER = ROOT / 'anyflip_rebuild.jsonl'
UA = 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
PUBLISHER = 'UAPKM Kavling10'
AUTHOR = 'Redaksi Kavling10'
SKIP_KEYS = {'prlwn/augv'}   # Majalah Kavling10 2026 is already live as book 30285
MAX_BYTES = 90_000_000
QUALITIES = (85, 78, 70, 62, 55)
RIGHTS = ('Dasar pengarsipan: penggunaan wajar (fair use) untuk arsip nirlaba; '
          'sumber tidak menyatakan lisensi. Hak cipta tetap pada Redaksi Kavling10/UAPKM Universitas Brawijaya.')


def fold(s: str) -> str:
    s = (s or '').replace('\u2013', '-').replace('\u2014', '-').replace('\u2018', "'").replace('\u2019', "'")
    s = s.replace('\u201c', '"').replace('\u201d', '"')
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().strip()


def clean(s: str) -> str:
    return ' '.join(html.unescape(s or '').split())


def plain(rendered: str, n: int = 300) -> str:
    t = re.sub(r'<[^>]+>', ' ', rendered or '')
    t = clean(t)
    if len(t) <= n:
        return t
    cut = t[:n].rsplit(' ', 1)[0]
    return cut + ' ...'


def subject_for(title: str) -> str:
    t = title.upper()
    kind = []
    if 'MAJALAH' in t: kind.append('Majalah')
    if 'KETAWANGGEDE' in t or t.startswith('KG ') or 'SWARA' in t: kind.append('Buletin')
    if 'PIKSILASI' in t: kind.append('Sastra; Buletin')
    if 'OSPEK' in t or 'JUROS' in t: kind.append('Ospek')
    base = ['Pers mahasiswa', 'Universitas Brawijaya', 'Jurnalisme kampus']
    out, seen = [], set()
    for p in base + kind:
        for q in p.split(';'):
            q = q.strip()
            if q and q.casefold() not in seen:
                seen.add(q.casefold()); out.append(q)
    return '; '.join(out)


def load_posts() -> dict:
    man = json.loads(MANIFEST.read_text())
    raw = {str(p['id']): p for p in json.loads(RAW.read_text())}
    by_key: dict[str, dict] = {}
    for p in man['posts']:
        for u in p['source_urls']:
            m = re.search(r'anyflip\.com/([^/]+)/([^/]+)', u['url'])
            if m:
                key = f'{m.group(1)}/{m.group(2)}'
                rec = {**p, 'content': ((raw.get(str(p['id'])) or {}).get('content') or {}).get('rendered', '')}
                by_key.setdefault(key, rec)
    return by_key


def unique_titles(by_key: dict) -> dict[str, str]:
    titles = {k: clean(v['title']) for k, v in by_key.items()}
    count: dict[str, list[str]] = {}
    for k, t in titles.items():
        count.setdefault(t.casefold(), []).append(k)
    out = dict(titles)
    for t, keys in count.items():
        if len(keys) > 1:
            for k in keys:
                year = by_key[k]['published'][:4]
                out[k] = f"{titles[k]} ({year})"
    # second pass: if still colliding, add post date
    seen: dict[str, list[str]] = {}
    for k, t in out.items():
        seen.setdefault(t.casefold(), []).append(k)
    for t, keys in seen.items():
        if len(keys) > 1:
            for k in keys:
                out[k] = f"{titles[k]} ({by_key[k]['published'][:10]})"
    assert len({t.casefold() for t in out.values()}) == len(out), 'title collision remains'
    return out


def fetch(session: requests.Session, url: str, tries: int = 4) -> bytes:
    last = None
    for i in range(tries):
        try:
            r = session.get(url, timeout=90)
            if r.status_code == 200 and r.content:
                return r.content
            last = f'HTTP {r.status_code}'
        except requests.RequestException as e:
            last = repr(e)
        time.sleep(3 * (i + 1))
    raise RuntimeError(f'{url}: {last}')


def get_config(session: requests.Session, key: str) -> dict:
    txt = fetch(session, f'https://online.anyflip.com/{key}/mobile/javascript/config.js').decode('utf-8', 'replace')
    m = re.search(r'var htmlConfig\s*=\s*(\{.*\});\s*$', txt, re.S)
    if not m:
        raise RuntimeError('no htmlConfig')
    return json.loads(m.group(1))


def page_url(key: str, name: str) -> str:
    """Resolve a config page path. Bare names live in files/large/; '../files/...'
    is relative to the viewer's mobile/ directory, i.e. <key>/files/..."""
    base = f'https://online.anyflip.com/{key}/'
    if name.startswith('../'):
        return base + name[3:]
    return base + 'files/large/' + name


def build_one(session, key: str, post: dict, title: str, delay: float) -> dict:
    cfg = get_config(session, key)
    meta = cfg['meta']; pages = cfg['fliphtml5_pages']
    n = int(meta['pageCount'])
    assert len(pages) == n, (len(pages), n)
    d = DL / key.replace('/', '_'); d.mkdir(parents=True, exist_ok=True)
    imgs: list[Path] = []
    for i, pg in enumerate(pages, 1):
        name = pg['n'][0]
        p = d / f'{i:04d}-{Path(name).name}'
        if not p.exists() or p.stat().st_size == 0:
            data = fetch(session, page_url(key, name))
            Image.open(io.BytesIO(data)).verify()
            tmp = p.with_suffix('.part'); tmp.write_bytes(data); tmp.replace(p)
            time.sleep(delay)
        imgs.append(p)
    w_pt = float(meta.get('pageWidth') or 595.0)
    chosen = None
    for q in QUALITIES:
        blobs = []
        for p in imgs:
            im = Image.open(p).convert('RGB')
            b = io.BytesIO(); im.save(b, 'JPEG', quality=q, optimize=True)
            blobs.append((b.getvalue(), im.size))
        pdf = img2pdf.convert([x[0] for x in blobs],
                              layout_fun=lambda w, h, res, _w=w_pt: (_w, _w * h / w, _w, _w * h / w))
        if len(pdf) <= MAX_BYTES:
            chosen = (q, pdf); break
        last = (q, pdf)
    q, pdf = chosen or last
    stem = re.sub(r'[^A-Za-z0-9]+', '-', fold(title)).strip('-')[:90]
    dst = PREP / f'{stem}.pdf'
    PREP.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(pdf)
    date = post['published'][:10]
    excerpt = plain(post.get('content', ''))
    desc = (f'Terbitan Kavling10 (Unit Aktivitas Pers Kampus Mahasiswa, Universitas Brawijaya), {n} halaman. '
            + (f'{excerpt} ' if excerpt else '')
            + f'Dirakit ulang dari gambar halaman pada penampil AnyFlip (bukan berkas PDF asli dari penerbit). '
            + f'Diposkan {date}. Sumber: {post["url"]} ; {meta.get("url","")} . ' + RIGHTS)
    subj = subject_for(title)
    embed_pdf_metadata(str(dst), title=fold(title), author=AUTHOR, subject=subj, keywords=subj,
                       publisher=PUBLISHER, publication_date=date, description=desc)
    rd = PdfReader(str(dst)); md = rd.metadata or {}
    assert len(rd.pages) == n, (len(rd.pages), n)
    assert str(md.get('/Title', '')) == fold(title) and str(md.get('/Author', '')) == AUTHOR
    assert str(md.get('/Publisher', '')) == PUBLISHER
    return {'key': key, 'post_id': post['id'], 'post_url': post['url'], 'title': fold(title), 'path': str(dst),
            'pages': n, 'bytes': dst.stat().st_size, 'jpeg_quality': q, 'date': date,
            'sha256': hashlib.sha256(dst.read_bytes()).hexdigest(),
            'anyflip_title': meta.get('title'), 'anyflip_url': meta.get('url'),
            'image_bytes': sum(p.stat().st_size for p in imgs), 'compressed': True,
            'rights': 'fair-use (operator ruling 2026-12-14)', 'status': 'built',
            'ts': time.strftime('%Y-%m-%dT%H:%M:%S')}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', default='', help='comma list of keys, e.g. zddnr/tfjw')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--delay', type=float, default=0.4)
    a = ap.parse_args()
    by_key = load_posts()
    titles = unique_titles(by_key)
    done = {}
    if LEDGER.exists():
        for l in LEDGER.read_text().splitlines():
            if l.strip():
                r = json.loads(l); done[r['key']] = r
    keys = [k for k in by_key if k not in SKIP_KEYS]
    if a.only:
        want = set(a.only.split(',')); keys = [k for k in keys if k in want]
    keys = [k for k in keys if done.get(k, {}).get('status') != 'built']
    if a.limit:
        keys = keys[:a.limit]
    print(f'publications={len(by_key)} skip={len(SKIP_KEYS)} queue={len(keys)}', flush=True)
    s = requests.Session(); s.headers['User-Agent'] = UA
    with LEDGER.open('a', encoding='utf-8') as lg:
        for i, k in enumerate(keys, 1):
            try:
                rec = build_one(s, k, by_key[k], titles[k], a.delay)
                print(f'[{i}/{len(keys)}] BUILT {k} {rec["pages"]}pp {rec["bytes"]/1e6:.1f}MB q{rec["jpeg_quality"]} {rec["title"]}', flush=True)
            except Exception as e:
                rec = {'key': k, 'title': titles[k], 'status': 'failed', 'error': repr(e)[:400], 'ts': time.strftime('%Y-%m-%dT%H:%M:%S')}
                print(f'[{i}/{len(keys)}] FAILED {k} {rec["error"]}', flush=True)
            lg.write(json.dumps(rec, ensure_ascii=False) + '\n'); lg.flush()
    print('done', flush=True)


if __name__ == '__main__':
    main()
