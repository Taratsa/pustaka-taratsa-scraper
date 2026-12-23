# Pustaka Taratsa Scraper

Scraper collection to gather books from various Indonesian digital library sources for upload to [https://pustaka.taratsa.id/](https://pustaka.taratsa.id/) — an Indonesian digital library platform.

## Sources

Every site below has scraped output in `output/`. "Tracked scraper" means the script is in this repository; rows marked "not tracked" were run from ad-hoc scripts that are not committed yet.

### Scraped with a tracked scraper

| Source | Host | Scraper(s) | Output |
|--------|------|------------|--------|
| Langka Logos | `langka.logosid.app` (the JSON API used by `scrape_langka_logos.py` now returns 404; the live catalogue is read through sitemap item pages) | `scrape_langka_logos.py`, `scrape_langka_colonial.py`, `scrape_langka_gerwani.py`, `scrape_langka_similar.py`, `scrape_langka_reader.py`, `output/langka_catalogue/sweep_parallel.py` | `langka_*`, `langka_catalogue/` |
| Ensiklopedia Perempuan | `perempuan.logosid.app` | `scrape_perempuan.py` | `perempuan/` |
| Papua documents (Logos) | `papua.logosid.app` | `scrape_papua_docs.py` | `papua_logosid/` |
| Logos 1998 | `1998.logosid.app` | `scrape_logosid_1998.py` | `logosid_1998/` |
| International Center on Nonviolent Conflict | `www.nonviolent-conflict.org` | `scrape_nonviolent_conflict.py` | `nonviolent_conflict/` |
| MasasilaM | `masasilam.com` | `scrape_masasilam.py` | `masasilam/` |
| Kacabenggala | `kabe.drepram.com` | `scrape_kabe.py` | `kabe/` |
| Kemendikdasmen repository | `repositori.kemendikdasmen.go.id` | `scrape_kemendikdasmen.py` | `kemendikdasmen/` (metadata) |
| Archipelago Anti-Authoritarian Archive | `archive.org` (`@archipelago-anti-authoritarian-archive`) | `scrape_archipelago_aaa.py` | `archipelago-aaa/` |
| Arsip Bawah Tanah | `archive.org` (`@arsip_bawah_tanah`) | `scrape_arsip_bawah_tanah.py` | `arsip_bawah_tanah/` |
| Bebaskan Buku | `archive.org` (`@bebaskanbuku`) | `scrape_bebaskanbuku.py` | `bebaskanbuku/` |
| Bajak Archive & Library | `archive.org` (`@bajak_archive_library`) | `scrape_bajak_archive_library.py` | `bajak-archive-library/` |
| Pustaka Merdeka Sopi | `archive.org` (`@pustaka_merdeka_sopi`) | `scrape_pustaka_merdeka_sopi.py` | `pustaka-merdeka-sopi/` |
| C2O Library | `archive.org` (`@c2olibrary`) | `scrape_c2olibrary.py` | `c2olibrary/` |
| Hyphen— | `archive.org` (`@hyphen_hyphenation`) | `scrape_hyphen_hyphenation.py` | `hyphen_hyphenation/` |
| Sedane (archive.org) | `archive.org` (`@sedane`) | `scrape_sedane.py` | `sedane/` |
| Majalah Sedane | `majalahsedane.org` | `scrape_majalah_sedane.py` | `majalah_sedane/` |
| Api Kartini | Google Drive | `scrape_kartini_drive.py` | `api_kartini*/` |
| Pustaka Agraria | `www.pustakaagraria.or.id` | `scrape_pustaka_agraria.py`, `scrape_pustaka_agraria_v2.py` | `pustaka_agraria_v2/` |
| Koalisi Seni | `koalisiseni.or.id` | `scrape_koalisiseni.py` | `koalisiseni/` |
| SEA Anarchist Library | `sea.theanarchistlibrary.org` | `scrape_sea_anarchist_library.py` | `anarchist_*/` |
| Anarchist Library (Indonesian) | `id.anarchistlibraries.net` | `scrape_anarchist_latest.py` | `anarchist_latest*/`, `anarchist_id_new/` |
| Khastara Perpusnas | `khastara.perpusnas.go.id` | `scrape_khastara_monograf.py` | `khastara_monograf/`, `khastara_manuskrip/`, `khastara_terbitan_berkala/` |
| Komnas Perempuan (reports) | `komnasperempuan.go.id` | `scrape_komnas_perempuan.py` | `komnas_perempuan/` |
| Komnas Perempuan library | `perpustakaan.komnasperempuan.go.id` | `scrape_komnas_perempuan_lib.py`, `scrape_komnas_perempuan_lib_detail.py` | `komnas_perempuan_lib/` |
| ELSAM library | `perpustakaan.elsam.or.id` | `scrape_elsam.py` | `elsam/`, `elsam_author/` |
| LPEM FEB UI Economic Outlook | `lpem.org` | `scrape_lpem_eo.py` | `lpem_economic_outlook/` |
| LPM Kavling 10 | `lpmkavling10.com` | `scrape_lpmkavling10*.py` | `lpmkavling10/` |
| YPKP 1965 | `ypkp1965.org` | `scrape_ypkp1965.py` | `ypkp_1965/` |
| 19651966 Perpustakaan Online | `19651966perpustakaanonline.wordpress.com` | `scrape_19651966perpustakaanonline.py` | `19651966perpustakaanonline/` |
| Kaoem Telapak | `kaoemtelapak.org` | `scrape_kaoemtelapak.py` | `kaoemtelapak_publications/` |
| OnnoWiki | `onnocenter.or.id` | `scrape_onnocenter.py` | `onnocenter/` |
| Koleksi Zine | `koleksizine.blogspot.com` | `scrape_koleksizine.py` | `koleksizine/` |
| Tengku Puteh | `tengkuputeh.com` | `scrape_tengkuputeh.py` | `tengkuputeh/` |
| Antinomi | `antinomi.org` | `scrape_antinomi.py` | `antinomi/` |
| ICW Laporan Akhir Tahun | `antikorupsi.org` | `scrape_antikorupsi_laporan.py` | `antikorupsi_laporan_akhir_tahun/` |
| Bambang Khusen | `bambangkhusenalmarie.wordpress.com` | `scrape_bambangkhusen.py` | `bambangkhusen/` |
| Marxists.org Indonesia | `www.marxists.org` | `scrape_marxists_indones.py` | `marxists_indones/`, `marxists_id/`, `marxists_gaps/` |
| Wikisource Indonesia (periodicals) | `id.wikisource.org` | `scrape_wikisource_periodicals.py` | `wikisource_indeks_terbitan_berkala/` |
| Gallica (BnF) | `gallica.bnf.fr` | `scrape_gallica_iiif.py`, `scrape_gallica_browser.py` | `logosid_1998/gallica/` |
| QiArchive | `qiarchive.org` | `scrape_qiarchive.py` | `qiarchive/` (metadata only so far) |
| Pussinbed | `pussinbed.com` | `scrape_pussinbed.py` | `pussinbed/` (metadata only so far) |
| Gerwani articles | `tribunal1965.org`, `chariotjournal.wordpress.com` | `build_gerwani_artikel.py` | `gerwani_artikel/` |
| MPN SIDAK OCR pages | `mpn.komdigi.go.id` | `scrape_mpn_gerwani_allowed.py` | (within `langka_gerwani/`) |

### Scraped, but the scraper is not tracked in this repository

| Source | Host | Output |
|--------|------|--------|
| Komnas HAM | `www.komnasham.go.id` | `komnas_ham/`, `komnas_ham_pub/` |
| WALHI | `www.walhi.or.id` | `walhi/` |
| ICEL | `icel.or.id` | `icel/` |
| JATAM | `jatam.org` | `jatam/` |
| Sokong | `sokongpublish.com` | `sokong/` |
| NSArchive (National Security Archive) | `nsarchive2.gwu.edu` | `nsarchive_nsaebb128/` |
| OAPEN | `library.oapen.org` | `oapen_118125/`, `oapen_118572/` |
| Sneevliet archive | `uvaerfgoed.nl` | `sneevliet/` |
| ISSI (Scribd) | `scribd.com` | `issi_scribd/` |
| Delpher / KB Netherlands | `resolver.kb.nl`, `delpher.nl` | `langka_kb/` |
| 1965 Perpustakaan drive links | `19651966perpustakaanonline.wordpress.com` | `perpus65_drive_links/` |
| Taringpadi, Tashwirul, Kurawal, Anarsip, Seas Onimaru, IAL | source host not recorded in the output files; to be confirmed | `taringpadi/`, `tashwirul/`, `kurawal/`, `anarsip/`, `seas_onimaru/`, `ial_new/` |
| Perpustaxaan | Google Drive links in output (`drive.google.com`) | `perpustaxaan/` |

Sources dropped from the repository: KontraS and Pustaka Budaya scrapers (commit `7a3aadb`).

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
```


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

### Known limitation: Google Drive folder links

Some Langka Logos records point at a Google Drive **folder** rather than a
single file (e.g. `id=376 Budaya Sumba` → 22 PDFs, `id=432 Arjunawijaya` →
15 PDFs). `_download_google_drive_file()` handles single-file `uc?export=download`
links only, so a folder URL saves a Drive interstitial as `<slug>.html` and the
record ends up with no PDF. These ids cannot be uploaded as a single book —
they are multi-file sets and would need either a folder-download pass or manual
handling. As of 2026-10-19, ids 376 and 432 are the known cases (`.html` left in
`output/langka_logos/docs/`; the upload filter only accepts `.epub`/`.pdf`, so
they are excluded from upload automatically).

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

### Scan PDFs through the browser reader

Scans on Langka item pages (`/i/<ID>/baca`) come from the site's own range
reader: `GET /i/<ID>/pdf` with `Range` and `x-ls-reader: 1` headers from a
same-origin page. Direct clients get 403 `Akses otomatis tidak diizinkan`, and
the route returns 416 without the reader header. `scrape_langka_reader.py`
drives logged-in Chrome over the DevTools Protocol, opens the item's `/baca`
reader page and reassembles the 512 KiB ranges into
`output/langka_logos/docs/<ID>.pdf` (resumable from `.part`, `--force` to
replace). Opening `/baca` uses one of the account's daily PDF reads.

```bash
# Chrome started with --remote-debugging-port=9222, or an omp browser-relay port
uv run python scrape_langka_reader.py LGK-28200 --cdp-url http://127.0.0.1:53943

# Accepts full /i/<ID>/baca URLs; --out-dir overrides the docs directory
uv run python scrape_langka_reader.py 'https://langka.logosid.app/i/LGK-28200/baca' \
  --out-dir ~/Downloads
```

Requires `websocket-client` and a Chrome tab session that is logged in to
`langka.logosid.app`.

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