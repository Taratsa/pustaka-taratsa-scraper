#!/usr/bin/env python3
"""Build the Pustaka upload manifest for the 61 HathiTrust volumes.

Metadata sources, in order of authority:
  1. HathiTrust reader metadata captured during probing (title, author, publisher,
     publicationDate, enumChron, catalogRecordNo, description);
  2. the Langka record that named the volume (summary, issuing-body line);
  3. nothing else. A field with no source stays empty instead of being invented,
     and anything taken from (2) is named as such in the description.
"""
import json
import re
from pathlib import Path

ROOT = Path('/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/logosid_1998')
PROBE = ROOT / 'hathitrust_probe.json'
VOLUMES = ROOT / 'hathitrust_volume_manifest.json'
SOURCE = ROOT / 'logos_hathitrust_sources.json'
OUT = ROOT / 'hathi_upload_manifest.json'

PLACE = {
    'washington', 'washington, d.c.', 'washington, d. c.', 'd.c.', 'd. c.', 'd.c.?',
    'ithaca', 'ithaca, n.y.', 'new york', 'new york, n.y.', 'n.y.', 'arlington',
    'arlington, va.', 'va.', 'springfield', 'springfield, va.', 'san francisco',
    'san francisco, ca', 'ca', 'london', 'amsterdam', 'jakarta', 'djakarta', 'sydney',
    'canberra', 'moscow', 'paris', 'tokyo', 'the hague', 'leiden', 'singapore',
}
YEAR_ONLY = re.compile(r'\[?\d{4}(?:[-\u2013]\d{2,4})?\]?$')

ORG_HINTS = ('department', 'bureau', 'service', 'agency', 'institute', 'university',
             'embassy', 'consulate', 'ministry', 'board', 'office', 'center', 'centre',
             'program', 'project', 'division', 'committee', 'council', 'association',
             'parliament', 'government', 'secretariat', 'directorate', 'commission')
ACRONYMS = {
    'cia': 'United States. Central Intelligence Agency',
    'fbis': 'United States. Foreign Broadcast Information Service',
    'jprs': 'United States. Joint Publications Research Service',
    'inr': 'United States. Department of State. Bureau of Intelligence and Research',
}


def clean(text):
    if not text:
        return ''
    text = text.replace('\u2019', "'").replace('\u02bc', "'").replace('\u02bb', "'")
    text = re.sub(r'\s+', ' ', text)
    return text.strip().strip('.').strip()


def split_responsibility(title):
    """'Title / statement of responsibility' -> (title, responsibility)."""
    if ' / ' in title:
        head, tail = title.split(' / ', 1)
        return clean(head), clean(tail)
    return clean(title), ''


def normalise_enum(enum):
    if not enum:
        return ''
    s = re.sub(r'\s+', ' ', enum).strip()
    s = re.sub(r'(\d)(no\.)', r'\1 \2', s)      # 1964no.203 -> 1964 no.203
    s = re.sub(r'([A-Za-z])(\d)', r'\1 \2', s)  # July5 -> July 5 (never splits years)
    s = re.sub(r'(\d)\s*:\s*', r'\1: ', s)      # 1965:Mar -> 1965: Mar
    s = re.sub(r'\s*-\s*(?=\d)', '-', s)
    # HathiTrust often repeats the publication year at the end: "1964 no.203-204 1964"
    years = re.findall(r'\b(?:19|20)\d{2}\b', s)
    if len(years) > 1 and s.endswith(years[-1]) and years[-1] in years[:-1]:
        s = s[: s.rfind(years[-1])].strip(' ,;')
    return s


def parse_publisher(raw):
    s = clean(raw)
    if not s:
        return ''
    s = s.replace('[', '').replace(']', '').split(';')[0].strip()
    if 's.n.' in s.lower():
        return ''
    body = s.split(':', 1)[1] if ':' in s else s
    kept = []
    for seg in (x.strip(' .,;:') for x in body.split(',')):
        if not seg:
            continue
        if YEAR_ONLY.fullmatch(seg):
            continue
        if not kept and seg.lower() in PLACE:
            continue                     # leading place name, not a publisher
        kept.append(seg)
    pub = ', '.join(kept).strip(' .,;:')
    return pub if len(pub) >= 3 else ''


def issuer_from_sub(sub, title):
    """title must be the base title, without the enum/chronology suffix."""
    if not sub or ' \u00b7 ' not in sub:
        return ''
    issuer = sub.split(' \u00b7 ')[-1]
    issuer = re.sub(r'\([^)]*HathiTrust author[^)]*\)', '', issuer)
    issuer = re.sub(r'\(per HathiTrust record\)', '', issuer)
    issuer = clean(issuer.split(';')[0])
    if not issuer:
        return ''
    head = ' '.join(title.lower().split()[:6])
    if head and issuer.lower().startswith(head[:25]):
        return ''                        # the work itself, not an issuing body
    return issuer


def author_from_responsibility(resp):
    """'compiled by Susan Finch and Daniel S. Lev' -> 'Susan Finch and Daniel S. Lev'."""
    if not resp:
        return ''
    m = re.match(r'(?:compiled|prepared|edited|written|translated|issued|published)\s+by\s+(.+)',
                 resp, re.I)
    person = clean(m.group(1)) if m else ''
    if not person or any(h in person.lower() for h in ORG_HINTS):
        return ''
    return person


def author_from_issuer(issuer):
    if not issuer:
        return ''
    bare = issuer.lower().replace('.', '').strip()
    if bare in ACRONYMS:
        return ACRONYMS[bare]
    if not any(h in issuer.lower() for h in ORG_HINTS):
        return ''
    issuer = re.sub(r'\s*\([^)]*\)', '', issuer)
    parts = [p.strip() for p in issuer.split(',') if p.strip()]
    return '. '.join(parts)


def clean_author(author):
    """The upload API splits authors on every comma; a comma inside parentheses
    splayed 'American University (Washington, D.C.)' into 'D.C.) American University (Washington'."""
    if not author:
        return ''
    out, depth = [], 0
    for ch in author:
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth = max(0, depth - 1)
        out.append(' ' if (ch == ',' and depth) else ch)
    return re.sub(r'\s+', ' ', ''.join(out)).strip()


def parse_date(publication_date, enum_chron):
    for candidate in (publication_date, enum_chron):
        if not candidate:
            continue
        m = re.search(r'(?:19|20)\d{2}', candidate)
        if m:
            return f'{m.group(0)}-01-01'
    return ''


def subject_terms(title, enum):
    blob = f'{title} {enum}'.lower()
    terms = ['Indonesia']
    mapping = [
        ('press', 'Press - Indonesia'),
        ('newspaper', 'Press - Indonesia'),
        ('communist', 'Communism - Indonesia'),
        ('pki', 'Partai Komunis Indonesia'),
        ('labor', 'Labor movement - Indonesia'),
        ('labour', 'Labor movement - Indonesia'),
        ('trade union', 'Labor unions - Indonesia'),
        ('sobsi', 'Labor unions - Indonesia'),
        ('translation', 'Translations from Indonesian and Chinese sources'),
        ('china', 'China - Politics and government'),
        ('foreign radio', 'Radio broadcasts - Asia'),
        ('daily report', 'Government publications - United States'),
        ('directory', 'Directories'),
        ('cabinet', 'Indonesia - Politics and government'),
        ('politic', 'Indonesia - Politics and government'),
        ('econom', 'Indonesia - Economic conditions'),
        ('army', 'Indonesia - Armed forces'),
        ('handbook', 'Indonesia - Handbooks, manuals, etc.'),
    ]
    for needle, term in mapping:
        if needle in blob and term not in terms:
            terms.append(term)
    return '; '.join(terms)


def main():
    probe = json.loads(PROBE.read_text())
    volumes = {v['hathi_id']: v for v in json.loads(VOLUMES.read_text())['volumes']}
    records = {r['langka_id']: r for r in json.loads(SOURCE.read_text())['records']}

    manifest = []
    for htid, pdata in probe.items():
        md = pdata.get('metadata') or {}
        vol = volumes.get(htid, {})
        langka_ids = vol.get('langka_ids', [])
        primary = records.get(langka_ids[0], {}) if langka_ids else {}
        sub = primary.get('sub') or ''

        raw_title = md.get('title') or ''
        title, responsibility = split_responsibility(raw_title)
        if len(title.split()) <= 2 and responsibility:
            # "Indonesia / prepared by American Embassy, Jakarta": the qualifier is the title
            title, responsibility = clean(raw_title), ''
        enum = normalise_enum(md.get('enumChron'))
        if enum and enum.lower() not in title.lower():
            title = f'{title}, {enum}' if title else enum
        title = title[:1].upper() + title[1:] if title else title

        author = clean_author(clean(md.get('author') or ''))
        author_note = ''
        if not author:
            issuer = issuer_from_sub(sub, title)
            fallback = author_from_issuer(issuer) or author_from_responsibility(responsibility)
            if fallback:
                author = clean_author(fallback)
                author_note = f' Corporate author from the catalogue attribution: {issuer}.'

        publisher = parse_publisher(md.get('publisher') or '')
        if not publisher:
            publisher = re.sub(r'\s*\([^)]*\)', '', issuer_from_sub(sub, title)).split(';')[0].strip(' .,')

        date = parse_date(md.get('publicationDate'), md.get('enumChron'))
        catalog = clean(md.get('catalogRecordNo') or '')

        summary = clean(primary.get('summary') or '')
        if summary.endswith('\u2026'):
            summary = summary[:-1].rstrip() + '.'
        resp_note = f' Statement of responsibility: {responsibility}.' if responsibility else ''
        provenance = (f'Digitized by Google; HathiTrust Full View, identifier {htid}'
                      + (f', catalog record {catalog}' if catalog else '')
                      + f'. Source: https://babel.hathitrust.org/cgi/pt?id={htid}.'
                      + (f' Langka record: {", ".join(langka_ids)}.' if langka_ids else ''))

        manifest.append({
            'hathi_id': htid,
            'title': title,
            'author': author,
            'publisher': publisher,
            'publication_date': date,
            'enum_chron': enum,
            'catalog_record': catalog,
            'description': ' '.join(x for x in (summary, resp_note, provenance, author_note) if x),
            'subject': subject_terms(title, enum),
            'keywords': '; '.join(x for x in ('HathiTrust', htid, 'Indonesia', 'Langka',
                                             ','.join(langka_ids), clean(md.get('description') or '')) if x),
            'pages': int(pdata['total']),
            'rights': (pdata.get('rights') or {}).get('head') or '',
            'reader_url': f'https://babel.hathitrust.org/cgi/pt?id={htid}',
            'langka_ids': langka_ids,
            'source_url': (vol.get('source_urls') or [''])[0],
            'source_pdf': str(ROOT / 'pdf' / f'{htid}.pdf'),
        })

    titles = [m['title'] for m in manifest]
    dupes = sorted({t for t in titles if titles.count(t) > 1})
    manifest.sort(key=lambda m: m['hathi_id'])
    OUT.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + '\n')

    print(f'wrote {OUT} ({len(manifest)} volumes)')
    print(f'duplicate titles within batch: {dupes or "none"}')
    print(f'no author: {[m["hathi_id"] for m in manifest if not m["author"]]}')
    print(f'no publisher: {[m["hathi_id"] for m in manifest if not m["publisher"]]}')
    for m in manifest:
        print(f"{m['hathi_id']:<22} {m['pages']:>5}p {m['publication_date'] or '----------'} | {m['title'][:80]}")


if __name__ == '__main__':
    main()
