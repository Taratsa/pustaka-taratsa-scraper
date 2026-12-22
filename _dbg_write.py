import importlib.util, json, zipfile, traceback
from ebooklib import epub
spec = importlib.util.spec_from_file_location('b', 'build_marxists_epubs.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)

E = json.load(open('output/marxists_indones/entries.json'))
e = [x for x in E if x['title'].startswith('Suara Rakyat')][0]

# monkeypatch write_epub to surface exceptions
orig = epub.write_epub
def spy(name, book, options=None):
    print('items:', [(type(i).__name__, i.file_name, len(i.content or '') if hasattr(i, 'content') else '') for i in book.get_items()])
    try:
        return orig(name, book, options)
    except Exception:
        traceback.print_exc()
        raise
epub.write_epub = spy
try:
    r = b.build_one(e, 0)
    print('status', r['status'], r.get('chapters'))
except Exception:
    traceback.print_exc()
