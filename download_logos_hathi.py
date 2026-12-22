#!/usr/bin/env python3
"""Download every HathiTrust source volume listed for Langka/Logos 1998.

Source: output/logosid_1998/hathitrust_volume_manifest.json (61 unique volumes)
Lengths: output/logosid_1998/hathitrust_probe.json (Leaf totals via the reader)

Per leaf: imgsrv/download/pdf -> <id>_pNNNNNN.pdf in
output/logosid_1998/hathitrust/<id>/leaves/. Resumable at leaf granularity.
Several CDP workers fetch in parallel through HathiTrust page targets; each
worker owns its own tab, so a challenge on one tab does not stall the others.
"""
import argparse
import base64
import json
import os
import queue
import sys
import threading
import time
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
  const b = await r.arrayBuffer();
  let s = '';
  const bytes = new Uint8Array(b);
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    s += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return JSON.stringify({status: r.status, ctype: r.headers.get('content-type'),
                         len: bytes.length, b64: btoa(s)});
})()
"""


def http_json(path):
    with urllib.request.urlopen(CDP_HTTP + path, timeout=15) as r:
        return json.load(r)


def create_tab(url):
    req = urllib.request.Request(CDP_HTTP + '/json/new?' + urllib.parse.quote(url, safe=''),
                                 method='PUT')
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


import urllib.parse  # noqa: E402  (used by create_tab)


class Worker:
    def __init__(self, name, ws_url, target_id, log):
        self.name = name
        self.target_id = target_id
        self.ws = create_connection(ws_url, timeout=300)
        self.seq = 0
        self.log = log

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
            raise RuntimeError(f'no value: {result.get("exceptionDetails")}')
        return json.loads(value)

    def reload(self, book):
        try:
            self.call('Page.navigate', {'url': f'{BASE}/cgi/pt?id={book}&seq=1'})
        except Exception as exc:
            self.log(f'{self.name}: navigate failed {exc}')
        time.sleep(12)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--delay', type=float, default=0.4)
    ap.add_argument('--max-leaves', type=int, default=0)
    ap.add_argument('--volumes', default='', help='comma-separated htid allow-list')
    args = ap.parse_args()

    manifest = json.loads(MANIFEST.read_text())
    probe = json.loads(PROBE.read_text())
    allow = {x.strip() for x in args.volumes.split(',') if x.strip()}
    volumes = [v for v in manifest['volumes'] if not allow or v['hathi_id'] in allow]
    OUT.mkdir(parents=True, exist_ok=True)

    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    lock = threading.Lock()

    def log(msg):
        print(time.strftime('%H:%M:%S'), msg, flush=True)

    # Build the work queue of (volume, seq) pairs still missing.
    tasks = queue.Queue()
    total_tasks = 0
    for v in volumes:
        ident = v['hathi_id']
        total = int((probe.get(ident) or {}).get('total') or 0)
        if not total:
            log(f'{ident}: no probed length, skipping')
            continue
        stem = OUT / ident
        (stem / 'leaves').mkdir(parents=True, exist_ok=True)
        have = {p.name for p in (stem / 'leaves').glob('*.pdf') if p.stat().st_size > 1024}
        for seq in range(1, total + 1):
            name = f'{ident}_p{seq - 1:06d}.pdf'
            if name in have:
                continue
            tasks.put((ident, seq, total, name))
            total_tasks += 1
            if args.max_leaves and total_tasks >= args.max_leaves:
                break
        if args.max_leaves and total_tasks >= args.max_leaves:
            break
    log(f'queue: {total_tasks} leaves across {len(volumes)} volumes; workers={args.workers}')

    pages = [t for t in http_json('/json/list') if t.get('type') == 'page']
    hat = [t for t in pages if 'hathitrust.org' in t.get('url', '')]
    workers = []
    for i in range(max(1, args.workers)):
        if i < len(hat):
            t = hat[i]
        else:
            t = create_tab(f'{BASE}/cgi/pt?id={volumes[0]["hathi_id"]}&seq=1')
            time.sleep(4)
        workers.append(Worker(f'w{i}', t['webSocketDebuggerUrl'], t['id'], log))
    log(f'workers: {[w.target_id for w in workers]}')

    stop = threading.Event()
    stats = {'ok': 0, 'fail': 0, 'bytes': 0}
    t0 = time.time()

    def run(worker):
        while not stop.is_set():
            try:
                ident, seq, total, name = tasks.get_nowait()
            except queue.Empty:
                return
            dest = OUT / ident / 'leaves' / name
            if dest.exists() and dest.stat().st_size > 1024:
                continue
            url = f'{BASE}/cgi/imgsrv/download/pdf?id={ident};orient=0;size=100;seq={seq};attachment=0'
            got = False
            for attempt in range(4):
                try:
                    res = worker.fetch(url)
                except Exception as exc:
                    log(f'{worker.name} {ident} seq {seq}: fetch error {exc}')
                    time.sleep(5 + 5 * attempt)
                    continue
                status = res.get('status')
                if status == 200 and 'pdf' in (res.get('ctype') or ''):
                    data = base64.b64decode(res['b64'])
                    if data.startswith(b'%PDF-'):
                        tmp = dest.with_suffix('.pdf.part')
                        tmp.write_bytes(data)
                        os.replace(tmp, dest)
                        with lock:
                            stats['ok'] += 1
                            stats['bytes'] += len(data)
                        got = True
                        break
                    log(f'{worker.name} {ident} seq {seq}: non-PDF body ({len(data)} B)')
                elif status == 429:
                    log(f'{worker.name} {ident} seq {seq}: 429, sleeping 60s')
                    time.sleep(60)
                else:
                    log(f'{worker.name} {ident} seq {seq}: HTTP {status}; reloading tab')
                    worker.reload(ident)
            if not got:
                with lock:
                    stats['fail'] += 1
                log(f'{worker.name} {ident} seq {seq}: GAVE UP ({seq}/{total})')
                with lock:
                    state[ident] = {'failed_seq': seq, 'updated': time.strftime('%Y-%m-%d %H:%M:%S')}
                    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n')
            time.sleep(args.delay)

    threads = [threading.Thread(target=run, args=(w,), daemon=True) for w in workers]
    for t in threads:
        t.start()

    # Progress reporting from the main thread.
    while any(t.is_alive() for t in threads):
        time.sleep(30)
        done = stats['ok'] + stats['fail']
        rate = done / max(time.time() - t0, 1) * 60
        remaining = tasks.qsize()
        eta = remaining / max(rate / 60, 0.01) / 60
        log(f'progress {done}/{total_tasks} ok={stats["ok"]} fail={stats["fail"]} '
            f'queued={remaining} {rate:.1f} leaves/min {stats["bytes"] / 1e9:.2f} GB ETA {eta:.0f} min')

    log(f'DONE ok={stats["ok"]} fail={stats["fail"]} bytes={stats["bytes"]} '
        f'in {(time.time() - t0) / 60:.1f} min')
    with lock:
        STATE.write_text(json.dumps({'stats': stats, 'updated': time.strftime('%Y-%m-%d %H:%M:%S')},
                                    ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    main()
