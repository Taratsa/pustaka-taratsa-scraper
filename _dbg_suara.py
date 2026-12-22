import importlib.util, json
from bs4 import BeautifulSoup
spec = importlib.util.spec_from_file_location('b', 'build_marxists_epubs.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)

E = json.load(open('output/marxists_indones/entries.json'))
e = [x for x in E if x['title'].startswith('Suara Rakyat')][0]
raw = b.fetch(e['url'])
html = b.decode(raw)
soup = BeautifulSoup(html, 'html.parser')
print('has body:', bool(soup.find('body')))
body = b.clean_body(soup, e['url'])
print('body is None:', body is None)
h = b.body_html(body) if body is not None else ''
print('html len:', len(h))
print(repr(h[:400]))
print('children:', [c.name for c in body.children if getattr(c, 'name', None)][:10])
