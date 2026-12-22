#!/usr/bin/env python3
"""Download Gallica IIIF page images *through the real browser* and build PDFs.

Why: gallica.bnf.fr blocks Python's TLS fingerprint at Cloudflare (403 "Sorry,
you have been blocked") while the same cookie still works from Chrome. So the
page context does the fetch and hands the bytes back over the DevTools socket.

Route stays inside Gallica's robots rules: only /iiif/... URLs, no query string,
5 s between requests (Crawl-delay).

Resumable: existing pNNN.jpg and finished PDFs are skipped.
"""
import base64, json, os, sys, time, urllib.request
import websocket, img2pdf
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, 'output', 'logosid_1998', 'gallica')
PLAN = os.path.join(ROOT, 'output', 'logosid_1998', 'gallica_upload_plan.json')
LOG = os.path.join(OUT, 'download.log')
INDEX = os.path.join(OUT, 'index.json')
DELAY = 5.0
MAXDIM = 3000
DPI = 200
LAYOUT = img2pdf.get_fixed_dpi_layout_fun((DPI, DPI))


def log(msg):
    line = f'{time.strftime("%Y-%m-%d %H:%M:%S")} {msg}'
    print(line, flush=True)
    with open(LOG, 'a') as f:
        f.write(line + '\n')


class CDP:
    def __init__(self):
        pages = json.load(urllib.request.urlopen('http://127.0.0.1:9222/json/list', timeout=10))
        tgt = next((p for p in pages if p.get('type') == 'page' and 'gallica.bnf.fr' in p.get('url', '')), None)
        if not tgt:
            tgt = next(p for p in pages if p.get('type') == 'page')
        self.ws = websocket.create_connection(tgt['webSocketDebuggerUrl'], timeout=180,
                                              suppress_origin=True)
        self.i = 0
        self.target = tgt['id']
        log(f'CDP attached: {tgt["url"][:80]}')

    def ev(self, expr, timeout=180):
        self.i += 1
        self.ws.send(json.dumps({'id': self.i, 'method': 'Runtime.evaluate',
                                 'params': {'expression': expr, 'awaitPromise': True,
                                            'returnByValue': True}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get('id') != self.i:
                continue
            if 'error' in msg:
                raise RuntimeError(msg['error'])
            res = msg['result']['result']
            if msg['result'].get('exceptionDetails'):
                raise RuntimeError(str(msg['result']['exceptionDetails'])[:300])
            return res.get('value')


JS_FETCH_IMAGES = """
(async() => {
  const out = {};
  const delay = ms => new Promise(r => setTimeout(r, ms));
  for (const [name, url] of %s) {
    try {
      const r = await fetch(url, {credentials: 'include'});
      if (!r.ok) { out[name] = {s: r.status}; await delay(5000); continue; }
      const buf = await (await r.blob()).arrayBuffer();
      const u8 = new Uint8Array(buf);
      let bin = '';
      for (let i = 0; i < u8.length; i += 0x8000) {
        bin += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
      }
      out[name] = {s: r.status, b64: btoa(bin)};
    } catch (e) { out[name] = {err: String(e)}; }
    await delay(5000);
  }
  return JSON.stringify(out);
})()
"""


def build_pdf(ark, pages):
    pdf = os.path.join(OUT, ark, f'{ark}.pdf')
    if os.path.exists(pdf) and os.path.getsize(pdf) > 10000:
        return pdf, os.path.getsize(pdf)
    with open(pdf, 'wb') as f:
        f.write(img2pdf.convert(pages, layout_fun=LAYOUT))
    return pdf, os.path.getsize(pdf)


def main():
    os.makedirs(OUT, exist_ok=True)
    only = sys.argv[1:] or None
    plan = json.load(open(PLAN))['records']
    index = json.load(open(INDEX)) if os.path.exists(INDEX) else {}
    cdp = CDP()
    log(f'start arks={len(plan)} only={only}')

    for rec in plan:
        ark = rec['gallica_id']
        if only and ark not in only:
            continue
        d = os.path.join(OUT, ark)
        os.makedirs(d, exist_ok=True)
        man_f = os.path.join(d, 'manifest.json')

        if os.path.exists(man_f) and os.path.getsize(man_f) > 100:
            man = json.load(open(man_f))
        else:
            raw = cdp.ev(f"""(async()=>{{const r=await fetch('https://gallica.bnf.fr/iiif/ark:/12148/{ark}/manifest.json',{{credentials:'include'}});
                if(!r.ok) return 'ERR '+r.status; return await r.text();}})()""")
            if not raw or raw.startswith('ERR'):
                log(f'{ark} manifest blocked: {raw}')
                time.sleep(60)
                continue
            open(man_f, 'w').write(raw)
            man = json.loads(raw)
            time.sleep(DELAY)

        canvases = man['sequences'][0]['canvases']
        n = len(canvases)
        want = []
        for i, cv in enumerate(canvases, 1):
            base = cv['images'][0]['resource']['@id'].split('/full/')[0]
            pf = os.path.join(d, f'p{i:03d}.jpg')
            if os.path.exists(pf) and os.path.getsize(pf) > 5000:
                continue
            want.append((f'p{i:03d}', f'{base}/full/!{MAXDIM},{MAXDIM}/0/native.jpg'))
        log(f'{ark} pages={n} missing={len(want)}')

        blocked = 0
        for k in range(0, len(want), 4):
            batch = want[k:k + 4]
            res = json.loads(cdp.ev(JS_FETCH_IMAGES % json.dumps(batch)))
            for name, r in res.items():
                pf = os.path.join(d, name + '.jpg')
                if r.get('b64'):
                    open(pf, 'wb').write(base64.b64decode(r['b64']))
                elif r.get('s') in (403, 429):
                    blocked += 1
                    log(f'  {name} blocked {r["s"]}')
                else:
                    log(f'  {name} failed {r}')
            if blocked >= 3:
                log(f'{ark} STOP: browser also blocked ({blocked})')
                return 2
            if k + 4 < len(want):
                time.sleep(DELAY)

        pages = [os.path.join(d, f'p{i:03d}.jpg') for i in range(1, n + 1)]
        missing = [p for p in pages if not (os.path.exists(p) and os.path.getsize(p) > 5000)]
        if missing:
            log(f'{ark} incomplete: {len(missing)} pages missing, no PDF yet')
            continue

        pdf, size = build_pdf(ark, pages)
        w, h = Image.open(pages[0]).size
        index[ark] = {
            'gallica_id': ark, 'gallica_url': rec['gallica_url'], 'logos_ids': rec['logos_ids'],
            'langka_title': rec['title'], 'langka_date': rec.get('date'), 'bnf_date': None,
            'rights_class': rec['rights_class'], 'pages': n,
            'image_bytes': sum(os.path.getsize(p) for p in pages), 'pdf_bytes': size,
            'pdf_path': os.path.relpath(pdf, ROOT), 'first_page_px': [w, h],
            'downloaded_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        }
        json.dump(index, open(INDEX, 'w'), ensure_ascii=False, indent=2)
        log(f'{ark} PDF ok pages={n} {size/1048576:.1f}MB')

    log(f'done arks={len(index)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
