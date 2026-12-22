import importlib.util, json
spec = importlib.util.spec_from_file_location('b', 'build_marxists_epubs.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
E = json.load(open('output/marxists_indones/entries.json'))
picks = {}
for e in E:
    if e.get('kind') != 'html':
        continue
    if e['title'].startswith('Penuntun'):
        picks['single'] = e
    if e['title'].startswith('Madilog'):
        picks['collection'] = e
    if 'Kehasilan' in e['title']:
        picks['odd'] = e
for k, e in picks.items():
    r = b.build_one(e, 0)
    print(k, '->', {x: r.get(x) for x in ('status', 'title', 'author', 'author_basis', 'date',
                                          'publisher', 'publisher_basis', 'chapters', 'bytes')})
    print('   sumber:', r.get('sumber'))
    print('   failed chapters:', r.get('failed_chapters'))
