#!/usr/bin/env python3
"""Download every HathiTrust source volume for Langka/Logos 1998 (image endpoint).

Why the image endpoint: `imgsrv/download/pdf` throttles after a few dozen leaves
(429 / 403 with a long cooldown), while `imgsrv/image?size=ppi:300` served a
252-leaf volume with no throttling. Each leaf is stored as a 300 ppi PNG plus its
hOCR word boxes, which is enough to build a searchable PDF afterwards.

Layout: output/logosid_1998/hathitrust/<htid>/leaves/<htid>_pNNNNNN.{png,hocr}
Resumable at leaf granularity. Parallel CDP workers, one browser tab each.
"""
import argparse
import base64
import json
import os
import queue
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from websocket import create_connection

CDP_HTTP = 'http://127.0.0.1:9222'
BASE = 'https://babel.hathitrust.org'
ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/logosid_1998')
MANIFEST = ROOT / 'hathitrust_volume_manifest.json'
PROBE = ROOT / 'hathitrust_probe.json'
OUT = ROOT / 'hathitrust'
STATE = ROOT / 'hathitrust_download_state.json'

JS = """
(async () => {
  const r = await fetch(URL, {credentials: 'include'});
  const t = r.headers.get('content-type') || '';
  let b64 = '', len = 0;
  if (r.status === 200 && (t.startsWith('image') || t.startsWith('text/html'))) {
    const b = new Uint8Array(await r.arrayBuffer());
    len = b.length;
    let s = '';
    for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode.apply(null, b.subarray(i, i + 0x8000));
    b64 = btoa(s);
  }
  return JSON.stringify({status: r.status, ctype: t, len: len, b64: b64});
})()
"""


def http_json(path):
    with urllib.request.urlopen(CDP_HTTP + path, timeout=15) as r:
        return json.load(r)


def new_tab(url):
    req = urllib.request.Request(CDP_HTTP + '/json/new?' + urllib.parse.quote(url, safe=''), method='PUT')
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


class Worker:
    def __init__(self, name, ws_url, target_id):
        self.name = name
        self.target_id = target_id
        self.ws = create_connection(ws_url, timeout=300)
        self.seq = 0
        self.challenges = 0

    def call(self, method, params=None):
        self.seq += 1
        ident = self.seq
        self.ws.send(json.dumps({'id': ident, 'method': method, 'params': params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get('id') == ident:
                if 'error' in msg:
                    raise RuntimeError(msg['error'])
                return msg.get('result', {})

    def fetch(self, url):
        expr = JS.replace('URL', json.dumps(url))
        result = self.call('Runtime.evaluate', {
            'expression': expr, 'awaitPromise': True, 'returnByValue': True})
        value = (result.get('result') or {}).get('value')
        if not value:
            raise RuntimeError(f'no value: {str(result.get("exceptionDetails"))[:200]}')
        return json.loads(value)

    def reload(self, book, seq):
        try:
            self.call('Page.navigate', {'url': f'{BASE}/cgi/pt?id={book}&seq={seq}'})
        except Exception as exc:
            log(f'{self.name}: navigate failed {exc}')
        time.sleep(20)


def log(msg):
    print(time.strftime('%H:%M:%S'), msg, flush=True)


def fetch_with_recovery(worker, url, book, seq, want, tries=3):
    res = {}
    for attempt in range(tries + 1):
        res = worker.fetch(url)
        if res['status'] == 200 and want in (res.get('ctype') or ''):
            return res
        if res['status'] == 429:
            return res
        if attempt < tries:
            worker.challenges += 1
            worker.reload(book, seq)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=5)
    ap.add_argument('--delay', type=float, default=0.2)
    ap.add_argument('--max-leaves', type=int, default=0)
    ap.add_argument('--volumes', default='')
    ap.add_argument('--ocr', action='store_true', default=True)
    args = ap.parse_args()

    manifest = json.loads(MANIFEST.read_text())
    probe = json.loads(PROBE.read_text())
    allow = {x.strip() for x in args.volumes.split(',') if x.strip()}
    volumes = [v for v in manifest['volumes'] if not allow or v['hathi_id'] in allow]
    OUT.mkdir(parents=True, exist_ok=True)

    tasks = queue.Queue()
    queued = 0
    for v in volumes:
        ident = v['hathi_id']
        total = int((probe.get(ident) or {}).get('total') or 0)
        if not total:
            log(f'{ident}: no probed length, skipping')
            continue
        (OUT / ident / 'leaves').mkdir(parents=True, exist_ok=True)
        for seq in range(1, total + 1):
            stem = str(OUT / ident / 'leaves' / f'{ident}_p{seq - 1:06d}')
            if os.path.exists(stem + '.png') and os.path.getsize(stem + '.png') > 1024 \
                    and os.path.exists(stem + '.hocr'):
                continue
            tasks.put((ident, seq, total, stem))
            queued += 1
            if args.max_leaves and queued >= args.max_leaves:
                break
        if args.max_leaves and queued >= args.max_leaves:
            break
    log(f'queue: {queued} leaves, {len(volumes)} volumes, workers={args.workers}')

    tabs = [t for t in http_json('/json/list') if t.get('type') == 'page' and 'hathitrust.org' in t.get('url', '')]
    workers = []
    for i in range(max(1, args.workers)):
        if i < len(tabs):
            t = tabs[i]
        else:
            t = new_tab(f'{BASE}/cgi/pt?id={volumes[0]["hathi_id"]}&seq=1')
            time.sleep(5)
        workers.append(Worker(f'w{i}', t['webSocketDebuggerUrl'], t['id']))
    log('workers: ' + ', '.join(w.target_id[:8] for w in workers))

    stats = {'png': 0, 'ocr': 0, 'fail': 0, 'bytes': 0, 'challenges': 0}
    lock = threading.Lock()
    t0 = time.time()

    def run(worker):
        while True:
            try:
                ident, seq, total, stem = tasks.get_nowait()
            except queue.Empty:
                return
            png, hocr = Path(stem + '.png'), Path(stem + '.hocr')
            if png.exists() and png.stat().st_size > 1024:
                data = png.read_bytes()
            else:
                res = fetch_with_recovery(
                    worker, f'{BASE}/cgi/imgsrv/image?id={ident};seq={seq};size=ppi:300',
                    ident, seq, 'image')
                if res.get('status') != 200 or 'image' not in (res.get('ctype') or ''):
                    with lock:
                        stats['fail'] += 1
                    log(f'{worker.name} {ident} seq {seq}: image HTTP {res.get("status")} '
                        f'{res.get("ctype")} - recording failure')
                    continue
                data = base64.b64decode(res['b64'])
                tmp = Path(str(png) + '.part')
                tmp.write_bytes(data)
                os.replace(tmp, png)
                with lock:
                    stats['png'] += 1
                    stats['bytes'] += len(data)
            if not hocr.exists():
                r2 = fetch_with_recovery(
                    worker, f'{BASE}/cgi/imgsrv/ocr?id={ident};seq={seq}', ident, seq, 'html')
                if r2.get('status') == 200:
                    tmp = Path(str(hocr) + '.part')
                    tmp.write_bytes(base64.b64decode(r2['b64']))
                    os.replace(tmp, hocr)
                    with lock:
                        stats['ocr'] += 1
            time.sleep(args.delay)

    threads = [threading.Thread(target=run, args=(w,), daemon=True) for w in workers]
    for t in threads:
        t.start()
    last = 0
    while any(t.is_alive() for t in threads):
        time.sleep(30)
        with lock:
            done = stats['png'] + stats['fail']
        rate = done / max(time.time() - t0, 1) * 60
        left = tasks.qsize()
        eta = left / max(rate, 0.01)
        if done != last:
            log(f'progress {done}/{queued} ok={stats["png"]} ocr={stats["ocr"]} fail={stats["fail"]} '
                f'challenges={sum(w.challenges for w in workers)} {rate:.1f}/min '
                f'{stats["bytes"] / 1e9:.2f} GB ETA {eta:.0f} min')
            last = done
    log(f'DONE ok={stats["png"]} ocr={stats["ocr"]} fail={stats["fail"]} '
        f'bytes={stats["bytes"]} in {(time.time() - t0) / 60:.1f} min')
    STATE.write_text(json.dumps({'stats': stats, 'finished': time.strftime('%Y-%m-%d %H:%M:%S')},
                                ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    main()
