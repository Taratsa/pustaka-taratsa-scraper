#!/usr/bin/env python3
"""Build an EPUB of 'Het proces Sneevliet' (1917) from Goobi/ALTO OCR.

Source: UvA Erfgoed, handle 11245/3.35100 (public domain).
OCR: UvA Goobi viewer ALTO full text; paragraphs reconstructed heuristically.
"""
import json, re, html, os, unicodedata, uuid, zipfile, datetime, statistics

SCRATCH = '/home/xx/.hermes/cache/scratch'
OUT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/sneevliet'
BUILD = os.path.join(OUT, 'epub')

TITLE = 'Het proces Sneevliet: de sociaal-democratie in Nederlandsch-Indië'
AUTHORS = ['A. Baars', 'H. Sneevliet']
PUBLISHER = 'Uitgegeven door de schrijvers, Semarang'
YEAR = '1917'
LANG = 'nl'
SOURCE_URL = 'https://uvaerfgoed.nl/viewer/!image/11245_3_35100/1/-/'
HANDLE = '11245/3.35100'

# ---------------------------------------------------------------- page data
def load_pages():
    raw = open(os.path.join(SCRATCH, 'uva_alto.xml'), encoding='utf-8').read()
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
    return html.unescape(s)

def page_number(lines):
    for idx in (0, 1, -1, -2):
        if len(lines) > abs(idx):
            l = lines[idx].strip().rstrip('.')
            if re.fullmatch(r'\d{1,3}', l):
                return int(l)
    return None

def clean_line(s):
    s = fix_entities(s).strip()
    s = s.replace('\u00ad', '')
    s = re.sub(r'(?<=[A-Za-z])\|(?=[A-Za-z])', '', s)      # b|ij -> bij
    s = re.sub(r'(?<=[A-Za-z]),(?=[a-z]\b)', '', s)        # da,t -> dat
    # frequent OCR confusions in this scan (b/h, digit-1/i)
    s = re.sub(r'\bBet\b', 'Het', s)
    s = re.sub(r'\bbet\b', 'het', s)
    s = re.sub(r'\bBeeft\b', 'Heeft', s)
    s = re.sub(r'\bbeeft\b', 'heeft', s)
    s = re.sub(r'\bhiet\b', 'hier', s)
    s = re.sub(r'\bbier\b', 'hier', s)
    s = re.sub(r'\bDp\b', 'De', s)
    s = re.sub(r'\bj\.\s?1\.', 'j.l.', s)
    s = s.replace('zij1', 'zij').replace('gij1', 'gij')
    s = s.replace('»', '\u201d')
    s = re.sub(r'\s+([,.;:?!])', r'\1', s)
    s = re.sub(r'_{2,}', '\u2014', s)
    s = re.sub(r'(?<!\.)\.\.(?!\.)', '.', s)
    s = re.sub(r'\s{2,}', ' ', s)
    s = s.strip()
    if s and not re.search(r'[\w\d]', s):
        return ''          # stray rule lines, slashes, bullets
    return s

# ---------------------------------------------------------------- chapters
# (start printed page, title, optional body-anchor regex, optional subtitle)
CHAPTERS = [
    (3,   'Voorwoord', None, None),
    (5,   '\u201eZegepraal\u201d', r'^ZEGEPRAAL\.?$', 'Het Indiër-artikel'),
    (11,  'Overzicht van de gebeurtenissen', r'^OVERZICHT VAN DE GEBEURTENISSEN', None),
    (12,  'Memorie van Verzet', r'^AFSCHRIFT$', 'van den Officier van Justitie'),
    (18,  'Dagvaarding', r'^DAGVAARDING\.?$', None),
    (26,  'De openbare rechtszitting', r'^DE OPENBARE RECHTSZITTING\.?$', 'Verhoor van den beklaagde'),
    (29,  'Getuigenverhoor', r'^GETUIGENVERHOOR\.?$', None),
    (37,  'Requisitoir', r'^REQUISITOIR\.?$', None),
    (45,  'Verdedigingsrede', r'^VERDEDIGINGSREDE$', 'Inleiding'),
    (69,  'I. Mijn politiek verleden en heden', r'^I\.\s*Mijn politiek verleden', 'zooals de Officier het ziet'),
    (85,  'II. De mentaliteit van den beklaagde', None, 'gelijk die is'),
    (130, 'III. De zoogenaamd haatzaaiende uitdrukkingen', r'^III\.\s*De zoogenaamde haatzaaiende', 'in mijn Indiër-artikel'),
    (269, 'IV. Mijn strafbaarheid op grond van art. 63a W.v.S.', r'^IV\s*Mijn strafbaarheid', None),
    (318, 'V. Art. 22 D.R. \u2014 Art. 49 W.v.S.', None, None),
    (336, 'Repliek', r'^REPLIEK\.?$', 'van den Officier van Justitie'),
    (341, 'Dupliek', None, None),
    (343, 'Het gewezen vonnis', r'^HET GEWEZEN VONNIS\.?$', 'Uit \u201eHet Vrije Woord\u201d van 20 December 1917'),
    (352, 'Naschrift', r'^NASCHRIFT\.?$', None),
    (354, 'Aanhangsel', r'^AANHANGSEL\.?$', 'Proeve eener beginselverklaring voor de I.S.D.V.'),
    (360, 'Geraadpleegde boeken en tijdschriften', None, None),
    (363, 'Aanbevolen socialistische lectuur', None, None),
    (365, 'Errata', r'^ERRATA\.?$', None),
    (366, 'Inhoud', r'^inhoud\.?$', None),
]

TERM = re.compile(r'[.!?:;\u201d\u2019"]$')

def build_pages():
    raw = load_pages()
    pages = []
    for p in raw:
        lines = [clean_line(l) for l in p['lines']]
        num = page_number([l for l in lines])
        body = [l for l in lines if l]
        if num is not None and body and body[0].rstrip('.') == str(num):
            body = body[1:]
        pages.append({'id': p['id'], 'printed': num, 'lines': body})
    return pages

def index_by_printed(pages):
    d = {}
    for i, p in enumerate(pages):
        if p['printed'] is not None:
            d.setdefault(p['printed'], []).append(i)
    return d

HEADINGS = re.compile(
    r'^(GETUIGENVERHOOR|REQUISITOIR|REPLIEK|DUPLIEK|HET GEWEZEN VONNIS|'
    r'OORSPRONKELIJKE TEKST|PRO JUSTITIA|AFSCHRIFT|IN NAAM DER KONINGIN|'
    r'RECHTDOENDE|DAGVAARDT|AANTEEKENINGEN VAN BEKLAAGDE)\.?$',
    re.I)


def is_heading(line):
    s = line.strip().lstrip('\u00ab\u2039*').strip()
    if not HEADINGS.match(s):
        return None
    return s.rstrip('.')


def paragraph_stream(lines, median):
    """Turn OCR text lines into blocks: ('p', text) or ('verse', [lines]) or ('h3', text)."""
    blocks = []
    cur = ''
    def flush():
        nonlocal cur
        if cur.strip():
            blocks.append(('p', cur.strip()))
        cur = ''
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line:
            # page break: only cut a paragraph here when it has grown unwieldy
            if len(cur) > 1800 and TERM.search(cur):
                flush()
            i += 1
            continue
        h = is_heading(line)
        if h and (not cur or len(cur) > 120):
            flush()
            blocks.append(('h3', h))
            i += 1
            continue
        # verse run: a poem block (>=4 short lines ending on commas/semicolons)
        run = verse_run(lines, i)
        if run:
            flush()
            blocks.append(('verse', [lines[i + k] for k in range(run)]))
            i += run
            continue

        if cur == '':
            cur = line
        elif cur.endswith('-') or cur.endswith('\u2010'):
            nxt = line.strip()
            # de-hyphenate: 'revolu-' + 'tionair' -> 'revolutionair';
            # real compounds ('West-' + 'Europa') keep the hyphen
            if nxt[:1].islower():
                cur = cur[:-1] + nxt
            elif nxt[:1].isupper() or nxt.startswith('\u201e'):
                cur = cur + nxt
            else:
                cur = cur + ' ' + nxt
        else:
            cur = cur + ' ' + line.strip()

        short = len(line) <= 0.80 * median
        if TERM.search(line) and short:
            flush()
        elif line.endswith(':') and i + 1 < len(lines) and lines[i + 1].startswith('\u201e'):
            flush()
        i += 1
    flush()
    return blocks


def is_verse_line(line):
    s = line.strip()
    if not s or len(s) > 52:
        return False
    return bool(re.search(r'[,;\u2014!?]$', s))


def verse_run(lines, i):
    """Length of a poem run starting at i: >=4 lines, >=70% comma/semicolon endings."""
    n = 0
    while i + n < len(lines) and len(lines[i + n]) <= 52 and lines[i + n].strip():
        n += 1
    if n < 4:
        return 0
    if any(l.rstrip().endswith('-') for l in lines[i:i + n]):
        return 0
    ok = sum(1 for l in lines[i:i + n] if re.search(r'[,;\u2014!?]$', l))
    digits = sum(1 for l in lines[i:i + n] if re.search(r'\d', l))
    if digits / n > 0.4:
        return 0
    if ok / n >= 0.6:
        return n
    return 0

def xhtml_escape(s):
    return (s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;'))

def render_paras(blocks):
    out = []
    for kind, val in blocks:
        if kind == 'verse':
            out.append('<div class="verse">' + '<br/>'.join(xhtml_escape(l) for l in val) + '</div>')
        elif kind == 'h3':
            out.append('<h3>' + xhtml_escape(val) + '</h3>')
        else:
            out.append('<p>' + xhtml_escape(val) + '</p>')
    return '\n'.join(out)

# ---------------------------------------------------------------- limits
def find_anchor(pages, printed, pattern):
    """Return (page_index, line_index) for the first line matching pattern at/after printed."""
    idx = index_by_printed(pages)
    if pattern is None:
        return None
    start = idx.get(printed, [None])[0]
    if start is None:
        # nearest page
        cands = [p for p in idx if p >= printed]
        if not cands:
            return None
        start = idx[min(cands)][0]
    rx = re.compile(pattern)
    for i in range(start, min(start + 3, len(pages))):
        for j, l in enumerate(pages[i]['lines']):
            if rx.match(l.strip()):
                return (i, j)
    return None

def main():
    pages = build_pages()
    median = statistics.median([len(l) for p in pages for l in p['lines'] if len(l) > 20])
    idx = index_by_printed(pages)

    # chapter start positions
    starts = []
    for num, title, anchor, sub in CHAPTERS:
        a = find_anchor(pages, num, anchor)
        starts.append({'num': num, 'title': title, 'sub': sub, 'anchor': a})

    # flatten the body into a single stream of (page_idx, line) with markers
    body_start = idx[3][0]
    end_page = max(idx)
    body_end = idx[end_page][0] + 1

    # sort chapter anchors; for chapters without one, use the page start
    for s in starts:
        if s['anchor'] is None:
            pi = idx.get(s['num'], [None])[0]
            if pi is None:
                cands = [p for p in idx if p >= s['num']]
                pi = idx[min(cands)][0]
            s['anchor'] = (pi, 0)
    # chapters without a printed heading: start at the paragraph boundary
    # instead of mid-sentence
    for s in starts:
        if s["num"] in (85, 318) and s["anchor"]:
            pi, li = s['anchor']
            # walk back through preceding lines until a paragraph start
            steps = 0
            while steps < 40:
                if li == 0:
                    if pi == 0:
                        break
                    pi -= 1
                    li = len(pages[pi]['lines']) - 1
                else:
                    li -= 1
                steps += 1
                prev = pages[pi]['lines'][li]
                nxt = pages[pi]['lines'][li + 1] if li + 1 < len(pages[pi]['lines']) else ''
                if prev.strip() and TERM.search(prev.strip()) and len(prev) <= 0.8 * median and nxt.strip():
                    li += 1
                    break
            s['anchor'] = (pi, li)

    starts.sort(key=lambda s: s['anchor'])

    # build per-chapter text
    chapters = []
    for k, s in enumerate(starts):
        pi, li = s['anchor']
        end = starts[k + 1]['anchor'] if k + 1 < len(starts) else (body_end, 0)
        all_lines = []
        p = pi
        j = li
        while (p, j) < end:
            if j == 0 and p > pi:
                all_lines.append('')   # page break marker
            stop = len(pages[p]['lines'])
            if end[0] == p and end[1] > j:
                stop = min(stop, end[1])
            all_lines.extend(pages[p]['lines'][j:stop])
            p += 1
            j = 0
            if p >= len(pages):
                break
        # heading lines are already in the stream only for anchored chapters
        chapters.append({'title': s['title'], 'sub': s['sub'], 'lines': all_lines, 'page': s['num']})

    # drop the heading lines that we re-add ourselves (caps headings at the anchor)
    def norm(s):
        s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode()
        return re.sub(r'[^a-z0-9]', '', s.lower())
    for ch in chapters:
        if ch['lines'] and norm(ch['lines'][0]) == norm(ch['title']):
            ch['lines'] = ch['lines'][1:]
        # 'ZEGEPRAAL.' vs title '„Zegepraal”' - compare on the first word
        if ch['lines'] and norm(ch['lines'][0]) and \
           norm(ch['title']).startswith(norm(ch['lines'][0])) and len(norm(ch['lines'][0])) > 3:
            ch['lines'] = ch['lines'][1:]
        # a printed heading wrapped over two or three lines: drop leading lines
        # whose words are all contained in the chapter title
        while ch['lines'] and ch['lines'][0].strip() == '':
            ch['lines'] = ch['lines'][1:]
        roman = re.match(r'^([IVX]+)\.', ch['title'])
        if roman and ch['lines'] and ch['lines'][0].strip().startswith(roman.group(1)):
            ch['lines'] = ch['lines'][1:]
            if ch['lines'] and len(ch['lines'][0]) < 70 and not TERM.search(ch['lines'][0]):
                ch['lines'] = ch['lines'][1:]
        first_words = [w for w in re.findall(r'[a-z]+', norm(ch['title'])) if len(w) > 2][:4]
        if first_words and ch['lines']:
            head = norm(ch['lines'][0])
            if len(first_words) >= 3 and head.startswith(''.join(first_words)[:14]):
                ch['lines'] = ch['lines'][1:]

    # render
    os.makedirs(os.path.join(BUILD, 'OEBPS', 'text'), exist_ok=True)
    os.makedirs(os.path.join(BUILD, 'OEBPS', 'images'), exist_ok=True)
    os.makedirs(os.path.join(BUILD, 'OEBPS', 'css'), exist_ok=True)
    os.makedirs(os.path.join(BUILD, 'META-INF'), exist_ok=True)

    files = []
    for n, ch in enumerate(chapters, start=1):
        paras = paragraph_stream(ch['lines'], median)
        head = f'<h2>{xhtml_escape(ch["title"])}</h2>'
        if ch['sub']:
            head += f'\n<p class="subtitle">{xhtml_escape(ch["sub"])}</p>'
        body = render_paras(paras)
        name = f'chapter-{n:02d}.xhtml'
        doc = f'''<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{LANG}" xml:lang="{LANG}">
<head>
  <meta charset="utf-8"/>
  <title>{xhtml_escape(ch["title"])}</title>
  <link rel="stylesheet" type="text/css" href="../css/style.css"/>
</head>
<body epub:type="bodymatter">
<section epub:type="chapter">
{head}
{body}
</section>
</body>
</html>
'''
        open(os.path.join(BUILD, 'OEBPS', 'text', name), 'w', encoding='utf-8').write(doc)
        files.append((name, ch['title']))
        print(f'{name}: {len(paras)} paragraphs, {sum(len(p) if isinstance(p,str) else sum(map(len,p[1])) for p in paras)} chars')

    json.dump([{'file': f, 'title': t} for f, t in files],
              open(os.path.join(OUT, 'chapters.json'), 'w'), ensure_ascii=False, indent=1)

if __name__ == '__main__':
    main()
