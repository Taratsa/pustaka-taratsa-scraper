#!/usr/bin/env python3
"""Probe HathiTrust reader lengths/metadata for all unique Langka source volumes."""
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path
from websocket import create_connection

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/logosid_1998')
MANIFEST = ROOT / 'hathitrust_volume_manifest.json'
OUT = ROOT / 'hathitrust_probe.json'
CDP_HTTP = 'http://127.0.0.1:9222'
BASE = 'https://babel.hathitrust.org'


def tabs():
    with urllib.request.urlopen(CDP_HTTP + '/json', timeout=10) as r:
        return json.load(r)


def choose_tab():
    pages = [t for t in tabs() if t.get('type') == 'page' and 'hathitrust.org' in t.get('url', '')]
    if not pages:
        raise RuntimeError('no HathiTrust page target found')
    # Prefer an ordinary reader page, not a Cloudflare challenge.
    pages.sort(key=lambda t: ('Just a moment' in (t.get('title') or ''), 'Full View' not in (t.get('title') or '')))
    return pages[0]['webSocketDebuggerUrl'], pages[0].get('id'), pages[0].get('url')


class CDP:
    def __init__(self, ws_url):
        self.ws = create_connection(ws_url, timeout=180)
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

    def eval(self, expression):
        result = self.call('Runtime.evaluate', {
            'expression': expression, 'returnByValue': True, 'awaitPromise': True
        })
        return (result.get('result') or {}).get('value')


def read_state(cdp):
    expr = """JSON.stringify((()=>{
      const p=(typeof HT!=='undefined' && HT.params)||{};
      return {title:document.title,url:location.href,total:p.totalSeq||null,
              metadata:p.metadata||null,rights:p.rights||null,hasOcr:!!p.hasOcr};
    })())"""
    value = cdp.eval(expr)
    return json.loads(value) if value else {}


def probe_one(cdp, ident):
    url = f'{BASE}/cgi/pt?id={ident}&seq=99999'
    cdp.call('Page.navigate', {'url': url})
    last = {}
    for wait in (8, 8, 8, 12):
        time.sleep(wait)
        try:
            state = read_state(cdp)
        except Exception as exc:
            state = {'error': f'{type(exc).__name__}: {exc}'}
        last = state
        if state.get('total'):
            return state
        if 'Just a moment' not in (state.get('title') or '') and state.get('metadata'):
            # Reader JS can expose metadata before totalSeq; give it one more wait.
            continue
        # Re-navigate after a challenge or a stalled navigation.
        try:
            cdp.call('Page.navigate', {'url': url})
        except Exception:
            pass
    return last


def main():
    data = json.loads(MANIFEST.read_text())
    existing = json.loads(OUT.read_text()) if OUT.exists() else {}
    ws, target_id, initial_url = choose_tab()
    print(f'using target {target_id} {initial_url}', flush=True)
    cdp = CDP(ws)
    for i, volume in enumerate(data['volumes'], 1):
        ident = volume['hathi_id']
        if ident in existing and existing[ident].get('total'):
            print(f'[{i}/{len(data["volumes"])}] cached {ident} {existing[ident]["total"]}', flush=True)
            continue
        print(f'[{i}/{len(data["volumes"])}] probing {ident}', flush=True)
        state = probe_one(cdp, ident)
        existing[ident] = state
        OUT.write_text(json.dumps(existing, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps({'id': ident, 'title': state.get('title'), 'total': state.get('total'), 'meta': state.get('metadata'), 'error': state.get('error')} , ensure_ascii=False), flush=True)
    ok = sum(bool(v.get('total')) for v in existing.values())
    print(f'DONE {ok}/{len(data["volumes"])} volumes with page counts; output={OUT}', flush=True)


if __name__ == '__main__':
    main()
