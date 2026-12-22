#!/usr/bin/env python3
"""Assemble the EPUB container for 'Het proces Sneevliet'."""
import os, json, zipfile, uuid, datetime, shutil, hashlib, re

OUT = '/home/xx/Documents/workspaces/pustaka-taratsa-scraper/output/sneevliet'
BUILD = os.path.join(OUT, 'epub')
TEXT = os.path.join(BUILD, 'OEBPS', 'text')
COVER_SRC = '/home/xx/.hermes/cache/scratch/sneevliet/cover_raw.jpg'

TITLE = 'Het proces Sneevliet'
SUBTITLE = 'de sociaal-democratie in Nederlandsch-Indi\u00eb'
AUTHORS = [('A. Baars', 'Baars, A.'), ('H. Sneevliet', 'Sneevliet, H.')]
PUBLISHER = 'Uitgegeven door de schrijvers, Semarang'
YEAR = '1917'
LANG = 'nl'
HANDLE = '11245/3.35100'
SOURCE_URL = 'https://uvaerfgoed.nl/viewer/!image/11245_3_35100/1/-/'
BOOK_UUID = 'urn:uuid:' + str(uuid.uuid5(uuid.NAMESPACE_URL, 'https://hdl.handle.net/' + HANDLE))
MODIFIED = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

CSS = """@charset "utf-8";
html { font-size: 100%; }
body {
  font-family: "Iowan Old Style", "Palatino Linotype", Palatino, "Book Antiqua", Georgia, serif;
  line-height: 1.55;
  margin: 0 5%;
  text-align: justify;
  hyphens: auto;
  -epub-hyphens: auto;
}
h1, h2, h3 { font-weight: normal; text-align: center; hyphens: none; }
h1 { font-size: 1.9em; margin: 2.2em 0 0.4em; line-height: 1.25; }
h2 { font-size: 1.45em; margin: 1.6em 0 0.7em; letter-spacing: 0.02em; }
h3 { font-size: 1.05em; font-variant: small-caps; letter-spacing: 0.06em;
     margin: 2em 0 0.8em; text-align: left; }
p { margin: 0; text-indent: 1.4em; orphans: 2; widows: 2; }
p.subtitle { text-align: center; text-indent: 0; font-style: italic;
             margin: -0.3em 0 1.6em; }
p.first, h2 + p, h3 + p, .verse + p, p.subtitle + p { text-indent: 0; }
.verse { margin: 1.2em 0 1.2em 1.8em; text-indent: 0; font-style: italic;
         line-height: 1.4; text-align: left; }
.cover { margin: 0; padding: 0; text-align: center; }
.cover img { max-width: 100%; max-height: 100%; }
.titlepage { text-align: center; margin-top: 18%; }
.titlepage .author { font-size: 1.1em; margin-top: 1.6em; letter-spacing: 0.04em; }
.titlepage .imprint { margin-top: 3em; font-size: 0.9em; line-height: 1.5; }
.colophon { font-size: 0.86em; line-height: 1.5; text-align: left; }
.colophon p { text-indent: 0; margin-bottom: 0.7em; }
.colophon h3 { text-align: left; margin-top: 1.4em; }
a { color: inherit; text-decoration: none; }
"""

TITLEPAGE = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{LANG}" xml:lang="{LANG}">
<head><meta charset="utf-8"/><title>{TITLE}</title>
<link rel="stylesheet" type="text/css" href="../css/style.css"/></head>
<body epub:type="frontmatter">
<section class="titlepage" epub:type="titlepage">
<h1>{TITLE}</h1>
<p class="subtitle">{SUBTITLE}</p>
<p class="author">door<br/>A. BAARS en H. SNEEVLIET</p>
<p class="imprint">{PUBLISHER}<br/>{YEAR}</p>
</section>
</body>
</html>
"""

COVER = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{LANG}" xml:lang="{LANG}">
<head><meta charset="utf-8"/><title>Omslag</title>
<link rel="stylesheet" type="text/css" href="../css/style.css"/></head>
<body epub:type="cover">
<section class="cover" epub:type="cover">
<img src="../images/cover.jpg" alt="Omslag van {TITLE}"/>
</section>
</body>
</html>
"""

COLOPHON = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{LANG}" xml:lang="{LANG}">
<head><meta charset="utf-8"/><title>Verantwoording</title>
<link rel="stylesheet" type="text/css" href="../css/style.css"/></head>
<body epub:type="backmatter">
<section class="colophon" epub:type="colophon">
<h2>Verantwoording</h2>
<p>Deze digitale uitgave is vervaardigd naar het exemplaar dat de Universiteitsbibliotheek
van Amsterdam online beschikbaar stelt: <em>Het proces Sneevliet: de sociaal-democratie in
Nederlandsch-Indië</em>, door A. Baars en H. Sneevliet, uitgegeven door de schrijvers,
Semarang 1917 (368 bladzijden).</p>
<p>Bron: UvA Erfgoed, <a href="{SOURCE_URL}">{SOURCE_URL}</a> —
persistent identifier <a href="https://hdl.handle.net/{HANDLE}">hdl.handle.net/{HANDLE}</a>.
Het werk is vrij van bekende auteursrechtelijke beperkingen.</p>
<p>De tekst is overgenomen uit de door de UvA gegenereerde OCR (ALTO). De originele
spelling, interpunctie en inconsequenties van 1917 zijn gehandhaafd; er is niet
gemoderniseerd en niet geredigeerd. Alinea's zijn uit de OCR-regels gereconstrueerd,
afbreekstreepjes aan het regeleinde zijn samengevoegd en duidelijke OCR-artefacten in
leestekens en ligaturen zijn hersteld. Onvermijdelijkerwijs blijven er herkenningsfouten
in de tekst staan; voor citaten gelieve men het gedrukte origineel of de digitale
facsimile te raadplegen.</p>
<p>De hoofdstukindeling volgt de inhoudsopgave die in het boek zelf is afgedrukt
(bladzijde 366–368).</p>
<p>Digitale uitgave voor Pustaka Taratsa, {datetime.date.today().year}.</p>
</section>
</body>
</html>
"""

def main():
    chapters = json.load(open(os.path.join(OUT, 'chapters.json')))
    os.makedirs(os.path.join(BUILD, 'OEBPS', 'css'), exist_ok=True)
    os.makedirs(os.path.join(BUILD, 'OEBPS', 'images'), exist_ok=True)
    os.makedirs(os.path.join(BUILD, 'META-INF'), exist_ok=True)

    open(os.path.join(BUILD, 'OEBPS', 'css', 'style.css'), 'w', encoding='utf-8').write(CSS)
    open(os.path.join(TEXT, 'titlepage.xhtml'), 'w', encoding='utf-8').write(TITLEPAGE)
    open(os.path.join(TEXT, 'cover.xhtml'), 'w', encoding='utf-8').write(COVER)
    open(os.path.join(TEXT, 'colophon.xhtml'), 'w', encoding='utf-8').write(COLOPHON)
    shutil.copyfile(COVER_SRC, os.path.join(BUILD, 'OEBPS', 'images', 'cover.jpg'))

    # nav
    items = ''.join(
        f'      <li><a href="text/{c["file"]}">{c["title"]}</a></li>\n' for c in chapters)
    nav = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{LANG}" xml:lang="{LANG}">
<head><meta charset="utf-8"/><title>Inhoud</title>
<link rel="stylesheet" type="text/css" href="css/style.css"/></head>
<body>
<nav epub:type="toc" id="toc">
  <h1>Inhoud</h1>
  <ol>
{items}  </ol>
</nav>
<nav epub:type="landmarks" id="landmarks" hidden="hidden">
  <ol>
    <li><a epub:type="cover" href="text/cover.xhtml">Omslag</a></li>
    <li><a epub:type="titlepage" href="text/titlepage.xhtml">Titelpagina</a></li>
    <li><a epub:type="bodymatter" href="text/{chapters[0]['file']}">Begin</a></li>
  </ol>
</nav>
</body>
</html>
"""
    open(os.path.join(BUILD, 'OEBPS', 'nav.xhtml'), 'w', encoding='utf-8').write(nav)

    # ncx
    points = ''.join(
        f"""    <navPoint id="np{n}" playOrder="{n}">
      <navLabel><text>{c['title']}</text></navLabel>
      <content src="text/{c['file']}"/>
    </navPoint>
""" for n, c in enumerate(chapters, start=1))
    ncx = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE ncx PUBLIC "-//NISO//DTD ncx 2005-1//EN" "http://www.daisy.org/z3986/2005/ncx-2005-1.dtd">
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1" xml:lang="{LANG}">
  <head>
    <meta name="dtb:uid" content="{BOOK_UUID}"/>
    <meta name="dtb:depth" content="1"/>
    <meta name="dtb:totalPageCount" content="0"/>
    <meta name="dtb:maxPageNumber" content="0"/>
  </head>
  <docTitle><text>{TITLE}</text></docTitle>
  <navMap>
{points}  </navMap>
</ncx>
"""
    open(os.path.join(BUILD, 'OEBPS', 'toc.ncx'), 'w', encoding='utf-8').write(ncx)

    creators = '\n'.join(
        f'    <dc:creator id="creator{n}">{name}</dc:creator>\n'
        f'    <meta refines="#creator{n}" property="file-as">{sort}</meta>\n'
        f'    <meta refines="#creator{n}" property="role" scheme="marc:relators">aut</meta>'
        for n, (name, sort) in enumerate(AUTHORS, start=1))

    manifest_items = ''.join(
        f'    <item id="ch{n:02d}" href="text/{c["file"]}" media-type="application/xhtml+xml"/>\n'
        for n, c in enumerate(chapters, start=1))
    spine_items = ''.join(
        f'    <itemref idref="ch{n:02d}"/>\n' for n in range(1, len(chapters) + 1))

    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="{LANG}">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">{BOOK_UUID}</dc:identifier>
    <dc:title id="title">{TITLE}: {SUBTITLE}</dc:title>
    <meta refines="#title" property="file-as">proces Sneevliet, Het</meta>
    <dc:language>{LANG}</dc:language>
{creators}
    <dc:publisher>{PUBLISHER}</dc:publisher>
    <dc:date>1917</dc:date>
    <dc:source>https://hdl.handle.net/{HANDLE}</dc:source>
    <dc:rights>Public domain</dc:rights>
    <dc:subject>Indonesia — History</dc:subject>
    <dc:subject>Sociaal-democratie</dc:subject>
    <dc:subject>Rechtszaak</dc:subject>
    <meta property="dcterms:modified">{MODIFIED}</meta>
    <meta name="cover" content="cover-image"/>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
    <item id="css" href="css/style.css" media-type="text/css"/>
    <item id="cover-image" href="images/cover.jpg" media-type="image/jpeg" properties="cover-image"/>
    <item id="cover" href="text/cover.xhtml" media-type="application/xhtml+xml"/>
    <item id="titlepage" href="text/titlepage.xhtml" media-type="application/xhtml+xml"/>
    <item id="colophon" href="text/colophon.xhtml" media-type="application/xhtml+xml"/>
{manifest_items}  </manifest>
  <spine toc="ncx">
    <itemref idref="cover"/>
    <itemref idref="titlepage"/>
{spine_items}    <itemref idref="colophon"/>
  </spine>
</package>
"""
    open(os.path.join(BUILD, 'OEBPS', 'content.opf'), 'w', encoding='utf-8').write(opf)

    container = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""
    open(os.path.join(BUILD, 'META-INF', 'container.xml'), 'w', encoding='utf-8').write(container)

    # zip: mimetype first, stored
    epub_path = os.path.join(OUT, 'Het proces Sneevliet - 1917.epub')
    if os.path.exists(epub_path):
        os.remove(epub_path)
    with zipfile.ZipFile(epub_path, 'w') as z:
        z.writestr('mimetype', 'application/epub+zip', compress_type=zipfile.ZIP_STORED)
        for root, dirs, files in os.walk(BUILD):
            dirs.sort()
            for f in sorted(files):
                full = os.path.join(root, f)
                rel = os.path.relpath(full, BUILD)
                z.write(full, rel, compress_type=zipfile.ZIP_DEFLATED)
    print('wrote', epub_path, os.path.getsize(epub_path), 'bytes')
    print('sha256', hashlib.sha256(open(epub_path, 'rb').read()).hexdigest())

if __name__ == '__main__':
    main()
