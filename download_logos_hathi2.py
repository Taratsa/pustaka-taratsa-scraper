#!/usr/bin/env python3
"""Download Langka/Logos-1998 HathiTrust volumes, rate-limit aware.

The image endpoint allows a burst and then returns 429. This runner:
  * treats 429 as a throttle, never as a failure: it retries the same leaf
  * pauses ALL workers for a shared cooldown when a throttle appears
  * adapts a global pacing interval: slower after a throttle, cautiously faster
    after a run of clean leaves
  * records only genuine give-ups in the state file, so a rerun retries them

Layout: output/logosid_1998/hathitrust/<htid>/leaves/<htid>_pNNNNNN.{png,hocr}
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


def log(msg):
    print(time.strftime('%H:%M:%S'), msg, flush=True)


class Worker:
    def __init__(self, name, ws_url, target_id):
        self.name = name
        self.target_id = target_id
        self.ws = create_connection(ws_url, timeout=300)
        self.seq = 0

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
        time.sleep(15)


class Pace:
    """Shared pacing + cooldown gate."""

    def __init__(self, interval):
        self.interval = interval
        self.lock = threading.Lock()
        self.next_at = 0.0
        self.cooldown_until = 0.0
        self.throttles = 0
        self.streak = 0

    def wait(self):
        while True:
            now = time.time()
            with self.lock:
                gate = max(self.next_at, self.cooldown_until)
            if now >= gate:
                return
            time.sleep(min(gate - now, 2.0))

    def mark_start(self):
        with self.lock:
            self.next_at = max(self.next_at, time.time() + self.interval)

    def ok(self):
        with self.lock:
            self.streak += 1
            if self.streak >= 80:
                # Stay below the observed quota: never tighten faster than 0.9 s global.
                if self.interval > 0.9:
                    self.interval = max(0.9, self.interval * 0.92)
                self.streak = 0
                self.throttles = 0

    def throttled(self):
        with self.lock:
            self.streak = 0
            self.throttles += 1
            self.interval = min(6.0, self.interval * 1.5 + 0.2)
            wait = min(180, 60 + 30 * self.throttles)
            self.cooldown_until = time.time() + wait
            return wait, self.interval


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--interval', type=float, default=0.8, help='seconds between requests, global')
    ap.add_argument('--max-leaves', type=int, default=0)
    ap.add_argument('--volumes', default='')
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
            tasks.put((ident, seq, stem))
            queued += 1
            if args.max_leaves and queued >= args.max_leaves:
                break
        if args.max_leaves and queued >= args.max_leaves:
            break
    log(f'queue: {queued} leaves, {len(volumes)} volumes, workers={args.workers}, interval={args.interval}')

    tabs = [t for t in http_json('/json/list')
            if t.get('type') == 'page' and 'hathitrust.org' in t.get('url', '')]
    workers = []
    for i in range(max(1, args.workers)):
        if i < len(tabs):
            t = tabs[i]
        else:
            t = new_tab(f'{BASE}/cgi/pt?id={volumes[0]["hathi_id"]}&seq=1')
            time.sleep(5)
        workers.append(Worker(f'w{i}', t['webSocketDebuggerUrl'], t['id']))
    log('workers: ' + ', '.join(w.target_id[:8] for w in workers))

    pace = Pace(args.interval)
    stats = {'png': 0, 'ocr': 0, 'fail': 0, 'bytes': 0}
    lock = threading.Lock()
    t0 = time.time()

    def get(worker, url, want, book, seq):
        """Fetch with throttle-aware retries. Returns (ok, b64)."""
        for _ in range(12):
            pace.wait()
            pace.mark_start()
            try:
                res = worker.fetch(url)
            except Exception as exc:
                log(f'{worker.name} fetch error {exc}')
                time.sleep(5)
                continue
            status = res.get('status')
            if status == 200 and want in (res.get('ctype') or ''):
                pace.ok()
                return True, res['b64']
            if status == 429:
                wait, interval = pace.throttled()
                log(f'{worker.name} 429 on {book} seq {seq}: global pause {wait}s '
                    f'(interval now {interval:.2f}s)')
                continue
            if status in (403, 503):
                log(f'{worker.name} {status} on {book} seq {seq}: reloading tab')
                worker.reload(book, seq)
                continue
            log(f'{worker.name} {book} seq {seq}: HTTP {status} {res.get("ctype")}')
            time.sleep(3)
        return False, None

    def student(worker):
        while True:
            try:
                ident, seq, stem = tasks.get_nowait()
            except queue.Empty:
                return
            png, hocr = Path(stem + '.png'), Path(stem + '.hocr')
            if not (png.exists() and png.stat().st_size > 1024):
                ok, b64 = get(worker, f'{BASE}/cgi/imgsrv/image?id={ident};seq={seq};size=ppi:300',
                              'image', ident, seq)
                if not ok:
                    with lock:
                        stats['fail'] += 1
                    log(f'{worker.name} GAVE UP image {ident} seq {seq}')
                    continue
                data = base64.b64decode(b64)
                tmp = Path(str(png) + '.part')
                tmp.write_bytes(data)
                os.replace(tmp, png)
                with lock:
                    stats['png'] += 1
                    stats['bytes'] += len(data)
            if not hocr.exists():
                ok, b64 = get(worker, f'{BASE}/cgi/imgsrv/ocr?id={ident};seq={seq}', 'html', ident, seq)
                if ok:
                    tmp = Path(str(hocr) + '.part')
                    tmp.write_bytes(base64.b64decode(b64))
                    os.replace(tmp, hocr)
                    with lock:
                        stats['ocr'] += 1

    threads = [threading.Thread(target=student, args=(w,), daemon=True) for w in workers]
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
            log(f'progress {done}/{queued} png={stats["png"]} ocr={stats["ocr"]} '
                f'fail={stats["fail"]} 429s={pace.throttles} interval={pace.interval:.2f}s '
                f'{rate:.1f} leaves/min {stats["bytes"] / 1e9:.2f} GB ETA {eta:.0f} min')
            last = done
    log(f'DONE png={stats["png"]} ocr={stats["ocr"]} fail={stats["fail"]} '
        f'429s={pace.throttles} bytes={stats["bytes"]} in {(time.time() - t0) / 60:.1f} min')
    STATE.write_text(json.dumps({'stats': stats, 'throttles': pace.throttles,
                                 'interval': pace.interval,
                                 'finished': time.strftime('%Y-%m-%d %H:%M:%S')},
                                ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    main()
