"""Validate EPUBs: mimetype/container/opf + strict XML parse of every XHTML."""
import sys, os, zipfile, glob
from lxml import etree

def check(path):
    out = {'file': os.path.basename(path), 'errors': [], 'chapters': 0, 'text_chars': 0}
    try:
        z = zipfile.ZipFile(path)
    except Exception as e:
        out['errors'].append(f'not a zip: {e}')
        return out
    names = z.namelist()
    if names[0] != 'mimetype':
        out['errors'].append('mimetype not first entry')
    if z.read('mimetype') != b'application/epub+zip':
        out['errors'].append('bad mimetype content')
    if 'META-INF/container.xml' not in names:
        out['errors'].append('no container.xml')
    opfs = [n for n in names if n.lower().endswith('.opf')]
    if not opfs:
        out['errors'].append('no opf')
        return out
    for n in opfs:
        try:
            etree.fromstring(z.read(n))
        except Exception as e:
            out['errors'].append(f'opf xml: {e}')
    for n in names:
        if n.lower().endswith(('.xhtml', '.html')):
            out['chapters'] += 1
            try:
                root = etree.fromstring(z.read(n))
                out['text_chars'] += len(''.join(root.itertext()))
            except Exception as e:
                out['errors'].append(f'{n}: {str(e)[:90]}')
    return out

if __name__ == '__main__':
    paths = sys.argv[1:] or glob.glob('output/marxists_indones/epub/*.epub')
    bad = 0
    for p in paths:
        r = check(p)
        flag = 'OK ' if not r['errors'] else 'BAD'
        if r['errors']:
            bad += 1
        print(f"{flag} {r['file'][:55]:57s} ch={r['chapters']:3d} chars={r['text_chars']:8d} {r['errors'][:2]}")
    print(f'\n{len(paths)-bad}/{len(paths)} clean')
