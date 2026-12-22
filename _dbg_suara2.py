import importlib.util, json, zipfile
spec = importlib.util.spec_from_file_location('b', 'build_marxists_epubs.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
E = json.load(open('output/marxists_indones/entries.json'))
e = [x for x in E if x['title'].startswith('Suara Rakyat')][0]
r = b.build_one(e, 0)
print({k: r.get(k) for k in ('status', 'chapters', 'file', 'bytes')})
z = zipfile.ZipFile(r['file'])
print(z.namelist())
