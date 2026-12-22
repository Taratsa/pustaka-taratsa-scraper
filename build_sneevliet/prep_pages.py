#!/usr/bin/env python3
"""Build chapter texts from Goobi viewer ALTO for UvA 11245_3_35100."""
import re, json, html, statistics, unicodedata

RAW = '/home/xx/.hermes/cache/scratch/uva_alto.xml'

def load_pages():
    raw = open(RAW, encoding='utf-8').read()
    blocks = re.findall(r'<Page ID="([^"]+)">(.*?)</Page>', raw, re.S)
    pages = []
    for pid, body in blocks:
        lines = [m.group(1) for m in re.finditer(r'<String CONTENT="([^"]*)"', body)]
        pages.append({'id': pid, 'lines': lines})
    return pages

def fix_entities(s):
    s = s.replace('&amp;amp;lt;', '<').replace('&amp;amp;gt;', '>')
    s = s.replace('&amp;quot;', '\u201d')
    s = s.replace('&amp;copy;', 'e')
    s = s.replace('&amp;amp;', '&').replace('&amp;lt;', '<').replace('&amp;gt;', '>')
    s = html.unescape(s)
    return s

def page_number(lines):
    for idx in (0, 1, -1, -2):
        if len(lines) > abs(idx):
            l = lines[idx].strip().rstrip('.')
            if re.fullmatch(r'\d{1,3}', l):
                return int(l), idx
    return None, None

def main():
    pages = load_pages()
    out = []
    widths = []
    for p in pages:
        lines = [fix_entities(l).strip() for l in p['lines']]
        num, idx = page_number(lines)
        body = [l for l in lines if l]
        if num is not None and body and body[0].strip().rstrip('.') == str(num):
            body = body[1:]
        widths += [len(l) for l in body if len(l) > 20]
        out.append({'id': p['id'], 'printed': num, 'lines': body})
    med = statistics.median(widths)
    print('median line width', med, 'pages', len(out))
    json.dump({'pages': out, 'median_width': med}, open('/home/xx/.hermes/cache/scratch/pages_clean.json', 'w'), ensure_ascii=False)

if __name__ == '__main__':
    main()
