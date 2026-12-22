import json, re, time, requests
from lxml import html

UA = 'PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)'
s = requests.Session()
s.headers['User-Agent'] = UA
rows = json.load(open('output/majalah_sedane/books_manifest.json', encoding='utf-8'))
out = {}
for r in rows:
    rec = {'penulis': None}
    try:
        d = html.fromstring(s.get(r['link'], timeout=60).content)
        for bad in d.xpath('//script|//style|//noscript'):
            bad.getparent().remove(bad)
        txt = ' '.join(d.text_content().split())
        # Bounded capture: from the "Penulis:" label up to the "Tanggal:" label, max 200 chars.
        m = re.search(r'Penulis:\s*(.{1,200}?)\s+Tanggal:', txt)
        if m:
            rec['penulis'] = m.group(1).strip()
    except Exception as e:
        rec['error'] = str(e)[:100]
    out[str(r['id'])] = rec
    time.sleep(0.4)
json.dump(out, open('output/majalah_sedane/web_penulis.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

def norm(x):
    return ' & '.join(p.strip() for p in (x or '').split(',')) if x else x

found = sum(1 for v in out.values() if v.get('penulis'))
diff = [(r['id'], r['author'], norm(out[str(r['id'])]['penulis'])) for r in rows
        if out[str(r['id'])].get('penulis') and norm(out[str(r['id'])]['penulis']) != r['author']]
missing = [(r['id'], r['title'][:50]) for r in rows if not out[str(r['id'])].get('penulis')]
print('rows', len(rows), 'web penulis found', found, 'differ after normalising ", " to " & "', len(diff), 'missing', len(missing))
for x in diff[:40]:
    print('DIFF', x)
for x in missing:
    print('MISSING', x)
