import json, re, time, requests
from lxml import html

UA = 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
s = requests.Session()
s.headers['User-Agent'] = UA
rows = [json.loads(l) for l in open('output/majalah_sedane/posts.jsonl', encoding='utf-8')]
out = {}
for i, p in enumerate(rows, 1):
    try:
        r = s.get(p['link'], timeout=60)
        d = html.fromstring(r.content)
        arts = d.xpath('//article')
        txt = ' '.join((arts[0] if arts else d).text_content().split())
        m = re.search(r'Penulis:\s*(.+?)\s+Tanggal:', txt)
        out[p['id']] = {'penulis': m.group(1).strip() if m else None, 'http': r.status_code}
    except Exception as e:
        out[p['id']] = {'penulis': None, 'error': str(e)[:120]}
    if i % 50 == 0:
        json.dump(out, open('output/majalah_sedane/web_penulis.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('progress', i, flush=True)
    time.sleep(0.5)
json.dump(out, open('output/majalah_sedane/web_penulis.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('DONE', len(out), 'found', sum(1 for v in out.values() if v.get('penulis')), flush=True)
