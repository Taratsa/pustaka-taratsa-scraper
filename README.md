# Pustaka Taratsa Scraper

Scraper collection to gather books from various Indonesian digital library sources for upload to [https://pustaka.taratsa.id/](https://pustaka.taratsa.id/) — an Indonesian digital library platform.

## Sources

| Source | URL | Description |
|--------|-----|-------------|
| Langka Logos | `https://langka.logosid.app/` | Paginated JSON API |
| Ensiklopedia Perempuan | `https://perempuan.logosid.app/` | Indonesian women's magazine, newspaper, and book archive |
| International Center on Nonviolent Conflict | `https://www.nonviolent-conflict.org/resource-library/?fwp_language=bahasa-indonesia` | Indonesian civil-resistance resource library |
| MasasilaM | `https://masasilam.com/api/books` | Indonesian books |
| Kacabenggala | `https://kabe.drepram.com/` | Static Next.js site with PDF downloads |
| Kemendikdasmen | Repositori perpustakaan Kemendikdasmen | Educational materials |
| Archipelago AAA | Archive.org collection | Historical archives |
| Pustaka Merdeka Sopi | `https://archive.org/details/@pustaka_merdeka_sopi` | Indonesian book archive |
| Api Kartini | Google Drive dump | Indonesian women's magazine archive |
| KontraS | `https://kontras.org/` | KontraS publications (books, zines, and fact sheets) |
| Pustaka Budaya | `https://pustakabudaya.id/` | Public digital library needing a member account to borrow books |
| Koalisi Seni | `https://koalisiseni.or.id/advokasi/penelitian/` | Research reports and publications (Google Drive PDFs) |
| SEA Anarchist Library | `https://sea.theanarchistlibrary.org/category/language/bahasa-indonesia` | Southeast Asian Anarchist Library — Bahasa Indonesia texts (paginated listing, EPUB/PDF) |

- `scrape_langka_logos.py` — Langka Logos API scraper
- `scrape_perempuan.py` — Ensiklopedia Perempuan scraper
- `scrape_nonviolent_conflict.py` — Indonesian ICNC Resource Library scraper
- `scrape_masasilam.py` — MasasilaM scraper
- `scrape_kabe.py` — Kacabenggala scraper
- `scrape_kemendikdasmen.py` — Kemendikdasmen scraper
- `scrape_archipelago_aaa.py` — Archipelago AAA scraper
- `scrape_pustaka_merdeka_sopi.py` — Pustaka Merdeka Sopi archive.org account scraper
- `scrape_kartini_drive.py` — Api Kartini Google Drive scraper
- `scrape_pustaka_agraria.py` — Pustaka Agraria Blogger scraper
- `scrape_kontras.py` — KontraS publications scraper
- `scrape_pustaka_budaya.py` — Pustaka Budaya scraper (requires borrowing, see below)
- `scrape_koalisiseni.py` — Koalisi Seni research and publications scraper
- `scrape_sea_anarchist_library.py` — SEA Anarchist Library Bahasa Indonesia scraper (EPUB preferred)
- `verify_pdf_metadata.py` — Verify embedded PDF metadata

## Requirements

This project uses **UV** for Python package management.

- Python: 3.14
- Install: `uv sync`
- Add package: `uv add <package>`
- Update: `uv sync`

## Output

All output goes to `output/`. The canonical layout (source name → output directory → file names) is defined in [`pustaka/config.py`](pustaka/config.py) and enforced by `tests/test_pustaka_config.py`.

```
output/
├── books.json / books.csv              # Langka Logos (root by default)
├── langka_logos/
├── perempuan/                          # books.json / books.csv + files/
├── nonviolent_conflict/                # books.json / books.csv + files/
├── masasilam/
├── kabe/
├── kemendikdasmen/
├── archipelago_aaa/
├── api_kartini/                        # api_kartini.json / api_kartini.csv
├── kontras/                            # books.json / books.csv + files/
├── pustaka_budaya/                     # books.json / books.csv + files/
├── koalisiseni/                        # books.json / books.csv + files/
├── sea-anarchist-library/              # books.json / books.csv + files/
└── pussinbed/
```

## Quick Start

```bash
# Run any script with UV (auto-uses venv)
uv run python scrape_langka_logos.py

# With options
uv run python scrape_langka_logos.py --download-covers --download-docs
uv run python scrape_langka_logos.py --download-docs-with-metadata

# Other scrapers
uv run python scrape_nonviolent_conflict.py --no-download-pdfs
uv run python scrape_masasilam.py
uv run python scrape_kabe.py
uv run python scrape_kemendikdasmen.py
uv run python scrape_archipelago_aaa.py
uv run python scrape_koalisiseni.py
uv run python scrape_sea_anarchist_library.py --fetch-details --embed-metadata
# Pustaka Budaya needs a logged-in browser cookie (see section below)
PUSTAKA_BUDAYA_COOKIE="..." uv run python scrape_pustaka_budaya.py --limit 3
```


## Pustaka Budaya (`pustakabudaya.id`)

The catalog is public, but the PDF of each book is only available after you
**borrow** it with a member account (POST `/books/{id}/borrow`, 30-day loan).
The scraper therefore needs an authenticated session:

1. Log in at <https://pustakabudaya.id/login> in your browser.
2. Copy the browser's cookie header value for `pustakabudaya.id` (the
   `remember_web_*`, `pustaka_budaya_session`, and `XSRF-TOKEN` cookies)
   and provide it via `PUSTAKA_BUDAYA_COOKIE` or `--session-cookie`.
   The scraper never stores or commits credentials; session cookies expire
   like your browser login.

```bash
# Metadata only (public catalog + detail pages; no account interaction)
uv run python scrape_pustaka_budaya.py --no-download-pdfs

# Borrow and download the first three books with a session cookie
PUSTAKA_BUDAYA_COOKIE="..." uv run python scrape_pustaka_budaya.py --limit 3

# Or store the cookie in a file (chmod 600) and point at it
uv run python scrape_pustaka_budaya.py --session-cookie /path/to/cookie --limit 3
```

Respects per-account borrowing limits: a failed borrow is recorded in the
manifest as `failed` (with the server's reason) and is never retried.
Outputs default to `output/pustaka_budaya/`:

- `books.json` / `books.csv`: normalized catalog + detail records.
- `books_manifest.json` / `books_manifest.csv`: borrow + download status per
  book.
- `calibre_import.csv`: Calibre-ready import rows.
- `files/<slug>.pdf`: the full borrowed PDF with embedded metadata.


## Ensiklopedia Perempuan (`perempuan.logosid.app`)

Fetches the site's complete, unpaginated JSON collections `/api/majalah`,
`/api/koran`, and `/api/buku`. Each collection has PDF previews at
`/api/preview/{kind}/{id}`. The site's separate article collection is not
scraped. The scraper does not call `/api/views`, so scraping does not inflate
the site's view counters.

```bash
# Fetch all three collections and download magazine, newspaper, and book PDFs
uv run python scrape_perempuan.py

# Metadata only
uv run python scrape_perempuan.py --no-download-pdfs

# Smoke test: first two records from each downloadable collection
uv run python scrape_perempuan.py --limit 2 --no-download-pdfs

# One collection or a separate output directory
uv run python scrape_perempuan.py --kind buku --out-dir output/perempuan-books
```

Outputs default to `output/perempuan/`:

- `books.json` / `books.csv`: normalized records with `kind`, source/detail
  URLs, and original collection fields.
- `books_manifest.json` / `books_manifest.csv`: PDF download status and
  metadata for `majalah`, `koran`, and `buku`. Magazine PDFs use the source
  `title` as `/Publisher` and include issue number/year in `/Title`.
- `files/<kind>-<id>-<title>.pdf`: downloaded previews with embedded PDF
  metadata unless `--no-embed-pdf-metadata` is set.

The API arrays are fetched in full; `--limit` only limits records written and
downloaded per selected collection.

## Langka Logos (`langka.logosid.app`)

Scrapes `https://langka.logosid.app/api/books` (paginated JSON) and writes normalized metadata to `output/books.json` and `output/books.csv`.

Optionally downloads cover images and document files.

### Common options

```bash
# Basic scraping
python3 scrape_langka_logos.py --out-dir output
python3 scrape_langka_logos.py --start-page 1 --end-page 2

# Download covers (optional)
python3 scrape_langka_logos.py --download-covers --covers-dir output/covers
# Docs are downloaded by default (only missing files)
python3 scrape_langka_logos.py --docs-dir output/docs
python3 scrape_langka_logos.py --docs-dir output/docs --insecure-ssl
# Disable docs download pass
python3 scrape_langka_logos.py --no-download-docs

# Download docs and immediately embed metadata (Info + XMP, good for Calibre-Web)
python3 scrape_langka_logos.py --download-docs-with-metadata --docs-dir output/docs
```

### Output

- `output/books.json`: `{ "meta": { ... }, "books": [ ... ] }`
- `output/books.csv`: one row per book

With `--download-docs` you also get:

- `output/docs/<id>-<slug>.pdf` (and other formats if present)
- `output/docs/docs_manifest.json`
- `output/docs/docs_manifest.csv`

The docs manifest repeats `title`, `author`, `category` from the API and sets `tags = [category]`.

Notes:
- 0‑byte downloads are treated as failures and removed.
- `--insecure-ssl` only relaxes TLS validation; it cannot fix hosts that return empty/blocked content.

### Embedded PDF Metadata (for Calibre / Calibre-Web)

To embed metadata directly *into* already-downloaded PDFs (Info dict + optional XMP), run:

```bash
python3 scrape_langka_logos.py \
  --write-pdf-metadata \
  --pdf-metadata-manifest output/docs/docs_manifest.json \
  --pdf-metadata-calibre-web-xmp
```

This writes:
- `/Title` = book `title`
- `/Author` = book `author`
- `/Subject` = book `category`
- `/Keywords` = `tags` (i.e. category)
- XMP `dc:title`, `dc:creator`, `dc:description`, `dc:subject` (so Calibre-Web's uploader can see author/title)

Optional:
- `--pdf-metadata-backup` to create `.bak` before rewriting
- `--pdf-metadata-limit N` to test on only the first N PDFs

## MasasilaM (`masasilam.com`)

Separate script for [`https://masasilam.com/api/books`](https://masasilam.com/api/books):

```bash
# List all books → output/masasilam/books.json + books.csv
python3 scrape_masasilam.py

# Larger page size (fewer HTTP calls)
python3 scrape_masasilam.py --limit 50

# Files are downloaded by default (only missing) + manifest
python3 scrape_masasilam.py --books-dir output/masasilam/files
# Disable file download pass
python3 scrape_masasilam.py --no-download-books
```

Outputs:

- `output/masasilam/books.json` / `books.csv` — raw API list fields + `source_page`
- With `--download-books`: `output/masasilam/files/<id>-<slug>.<ext>` and `books_manifest.json` / `.csv` with `title`, `author` (`authorNames`), `category`, `tags` (category + split `genres`)

## Kacabenggala / [kabe.drepram.com](https://kabe.drepram.com/)

Static Next.js site: work list from `/` or `/works`, each `/works/<slug>` exposes schema.org `Book` JSON-LD and a PDF at `/api/documents/file/...`.

```bash
python3 scrape_kabe.py
python3 scrape_kabe.py --index /works --out-dir output/kabe
# PDFs are downloaded by default (only missing files), with metadata embedding (Info + XMP)
python3 scrape_kabe.py --files-dir output/kabe/files
# Disable PDF download pass
python3 scrape_kabe.py --no-download-pdfs
# Re-embed only (uses books_manifest.json; needs `pypdf` in `.pydeps` like Langka scraper)
python3 scrape_kabe.py --embed-pdf-metadata-only --files-dir output/kabe/files
```

Use `--no-embed-pdf-metadata` with `--download-pdfs` to skip embedding. `--embed-backup` keeps a `.bak` before rewriting.

Outputs:

- `output/kabe/books.json` / `books.csv`: `slug`, `title`, `author`, `year`, `pdf_url`, `url`, …
- With `--download-pdfs`: `output/kabe/files/<slug>.pdf` plus `books_manifest.json` / `.csv` (includes `subject`, `description`, `publisher` = **Kacabenggala** in PDF Info `/Company` and XMP `dc:publisher`)

Shared helper: `pdf_metadata_embed.py` (also used by `scrape_langka_logos.py` / `scrape_books.py` for PDF metadata).

## Api Kartini Google Drive dump

Use this when you want all `/file/d/<id>/edit` documents linked from Api Kartini:

```bash
# Download all files listed in output/api_kartini.json and embed PDF metadata (Info + XMP)
python3 scrape_kartini_drive.py --source-json output/api_kartini.json --out-dir output/api_kartini

# If files already exist, only (re)embed metadata from manifest
python3 scrape_kartini_drive.py --embed-metadata-only --out-dir output/api_kartini
# Disable download pass explicitly
python3 scrape_kartini_drive.py --no-download-files --out-dir output/api_kartini
```

Notes:
- Default embedded metadata: `author = "Majalah Api Kartini"`, `subject = "Api Kartini"`, `publisher = "Jajasan Melati"`.
- XMP is enabled by default to improve Calibre-Web ingestion reliability.
- Disable metadata embedding with `--no-embed-metadata`, or disable XMP with `--no-xmp`.

### Verify embedded metadata (pre Calibre-Web import)

```bash
python3 verify_pdf_metadata.py --dir output/api_kartini
```

Writes:
- `output/api_kartini/metadata_audit.json`
- `output/api_kartini/metadata_audit.csv`

Required for `ok` status in the audit: PDF Info `Title`, `Author`, `Company` (publisher), and XMP presence.