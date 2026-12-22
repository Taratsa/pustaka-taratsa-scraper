import importlib.util, json, zipfile, traceback
from ebooklib import epub
import ebooklib.epub as E

spec = importlib.util.spec_from_file_location('b', 'build_marxists_epubs.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
E2 = json.load(open('output/marxists_indones/entries.json'))
e = [x for x in E2 if x['title'].startswith('Suara Rakyat')][0]

orig_items = E.EpubWriter._write_items
def patched(self):
    for item in self.book.get_items():
        try:
            if isinstance(item, E.EpubNcx):
                data = self._get_ncx()
            elif isinstance(item, E.EpubNav):
                data = self._get_nav(item)
            else:
                data = item.get_content()
            print('WRITE', item.file_name, type(item).__name__, 'len', len(data) if data is not None else None)
            self.out.writestr(self.zipinfo(f"{self.book.FOLDER_NAME}/{item.file_name}"), data)
        except Exception:
            print('FAIL on', item.file_name)
            traceback.print_exc()
            raise
E.EpubWriter._write_items = patched
r = b.build_one(e, 0)
print('status', r['status'], r.get('chapters'))
print(zipfile.ZipFile(r['file']).namelist())
