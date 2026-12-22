import importlib.util, json, random, time
spec = importlib.util.spec_from_file_location('d', 'scrape_komnas_perempuan_lib_detail.py')
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)
ids = list(json.load(open('output/komnas_perempuan_lib/ids.json'))['ids'])
random.seed(11)
sample = random.sample(ids, 12) + ['10838', '12415']
n_att = 0
for i in sample:
    h = d.S.get(f'{d.B}/index.php?p=show_detail&id={i}', timeout=60).text
    r = d.parse(h, i)
    n_att += r['has_attachment']
    print(i, '|', r['title'][:50], '|', r['authors'][:1], '|', r['publisher'][:25], '|', r['year'], '| att', r['has_attachment'], r['fids'], '|', r['attach_html'][:80])
    time.sleep(0.4)
print('with attachment:', n_att, 'of', len(sample))
