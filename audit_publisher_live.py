import sys, re, html, json, collections, pathlib
sys.path.insert(0, '/home/xx/data/apps/agraria-upload')
import upload_agraria as u

R = pathlib.Path('output/langka_colonial')
U = [json.loads(l) for l in open(R / 'upload_log.jsonl')]
M = {m['primary_id']: m for m in json.load(open(R / 'manifest.json'))}
books = sorted((int(r['book']), r['primary_id']) for r in U if r.get('book'))
s, _ = u.new_session()
wrong, c = [], collections.Counter()
for bid, pid in books:
    t = s.get(u.BASE + f'/book/{bid}/', timeout=40).text
    i = t.find('id="title"')
    x = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', '|', t[i - 100:][:2500])))
    m = re.search(r'Penerbit:\s*\|([^|]*)\|', x)
    v = m.group(1).strip() if m else ''
    want = M[pid]['publisher'] or ''
    c[v] += 1
    if v == 'Taratsa':
        wrong.append({'book': bid, 'primary_id': pid, 'should_be': want})
print('live publisher values:', dict(c))
print('wrong Taratsa:', len(wrong), 'of', len(books))
json.dump(wrong, open(R / 'publisher_fix_needed.json', 'w'), indent=1)
print('sample:', wrong[:5])
