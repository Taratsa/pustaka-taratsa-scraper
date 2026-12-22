import importlib.util, json, zipfile
from ebooklib import epub
spec = importlib.util.spec_from_file_location('b', 'build_marxists_epubs.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)

E = json.load(open('output/marxists_indones/entries.json'))
e = [x for x in E if x['title'].startswith('Suara Rakyat')][0]
raw = b.fetch(e['url'])
html = b.decode(raw)
from bs4 import BeautifulSoup
soup = BeautifulSoup(html, 'html.parser')
body = b.clean_body(soup, e['url'])
content = b.body_html(body)

for label, c in [('original', content), ('simple', '<h1>Hi</h1><p>text</p>')]:
    book = epub.EpubBook()
    book.set_identifier('t-' + label)
    book.set_title('T')
    book.set_language('id')
    c0 = epub.EpubHtml(title='T', file_name='ch000.xhtml', lang='id')
    c0.content = c
    book.add_item(c0)
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ['nav', c0]
    out = f'/tmp/t_{label}.epub'
    epub.write_epub(out, book, {})
    z = zipfile.ZipFile(out)
    print(label, len(c), '->', len(z.namelist()), z.namelist()[:6])
    print('   content empty?', c0.get_content()[:60])
print('--- try lxml parse of content ---')
from lxml import etree
try:
    etree.fromstring('<html><body>' + content + '</body></html>')
    print('xml ok')
except Exception as ex:
    print('xml FAIL:', str(ex)[:200])
