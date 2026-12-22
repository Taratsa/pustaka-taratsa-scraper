import json, os, time, html, requests
from collections import Counter

ENV = dict(l.strip().split('=', 1) for l in open('/home/xx/.hermes/skills/productivity/pustaka-taratsa-upload/cookies.env') if '=' in l)
BASE = 'https://old-pustaka.taratsa.id'
WS = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper'
OUT = os.path.join(WS, 'output', 'komnas_perempuan')
manifest = json.load(open(os.path.join(OUT, 'manifest.json')))


def sess():
    s = requests.Session()
    s.headers['User-Agent'] = 'Hermes-Upload/1.0'
    for k in ('cf_clearance', 'session', 'remember_token'):
        s.cookies.set(k, ENV[k], domain='.taratsa.id' if k == 'cf_clearance' else 'old-pustaka.taratsa.id')
    return s


S = sess()
out = []
for m in manifest:
    if not m['status'].startswith('downloaded') or not m.get('file') or not os.path.exists(m['file']):
        continue
    title = html.unescape(m['title']).strip()
    status, hit, count = '?', None, None
    for attempt in range(4):
        try:
            r = S.get(BASE + '/api/webhook/check', params={'title': title, 'format': 'pdf'}, timeout=60)
            if r.status_code == 200:
                d = r.json()
                count = d.get('count')
                ex = [b for b in d.get('results', []) if b.get('exact_match') and b.get('has_format')]
                status = 'EXISTS' if ex else 'MISSING'
                hit = (ex[0].get('book_id') or ex[0].get('id')) if ex else None
                break
            status = f'HTTP{r.status_code}'
        except Exception as e:
            status = 'ERR ' + str(e)[:60]
        time.sleep(3)
    out.append({'id': m['id'], 'title': title, 'file': m['file'], 'date': m['date'],
                'size_mb': round(os.path.getsize(m['file']) / 1e6, 1),
                'status': status, 'count': count, 'hit': hit})
    print(len(out), status, title[:60], flush=True)
    time.sleep(0.5)

json.dump(out, open(os.path.join(OUT, 'check_result.json'), 'w'), ensure_ascii=False, indent=1)
print('DONE', len(out), Counter(o['status'] for o in out), flush=True)
