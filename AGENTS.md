# pustaka-taratsa-scraper

Scraper collection to gather books from various Indonesian digital library sources for upload to [https://pustaka.taratsa.id/](https://pustaka.taratsa.id/) — an Indonesian digital library platform.

## Sources

|Source|URL|Description|
|---|---|---|
|Langka Logos|`https://langka.logosid.app/`|Paginated JSON API|
|MasasilaM|`https://masasilam.com/api/books`|Indonesian books|
|Kacabenggala|`https://kabe.drepram.com/`|Static Next.js site with PDF downloads|
|Kemendikdasmen|Repositori perpustakaan Kemendikdasmen|Educational materials|
|Archipelago AAA|Archive.org collection|Historical archives|
|Bajak Archive & Library|Archive.org account `@bajak_archive_library`|Indonesian book archive (uploader `bajakarsip@protonmail.com`)|
|Bebaskan Buku|Archive.org account `@bebaskanbuku`|Book archive (uploader `bebaskanbuku`)|
|SEDANE|Archive.org account `@sedane`|Labour research archive (uploader `perburuhan.sedane@gmail.com`)|
|Pustaka Merdeka Sopi|Archive.org account `@pustaka_merdeka_sopi`|Indonesian book archive (uploader `pustakamerdekasopi@gmail.com`)|
|Api Kartini|Google Drive dump|Indonesian women's magazine archive|
|Pussinbed|Various sources|Book aggregator|
|QiArchive|Archive.org|General archive|
|Pustaka Agraria|`https://www.pustakaagraria.or.id/`|Agrarian books and publications|
|Koalisi Seni|`https://koalisiseni.or.id/advokasi/penelitian/`|Research reports and publications (Google Drive PDFs)|
|SEA Anarchist Library|`https://sea.theanarchistlibrary.org/category/language/bahasa-indonesia`|Southeast Asian Anarchist Library — Bahasa Indonesia texts (paginated listing, EPUB preferred / PDF, per-book Publication→publisher, pubdates, notes→description)|

## Package Structure

```
pustaka/               # Core library
├── cli.py             # CLI argument parsing
├── config.py          # Configuration management
├── epub.py            # EPUB (Dublin Core) metadata embedding
├── http.py            # HTTP client with retry/logging
├── io.py              # File I/O utilities
├── manifest.py        # Manifest tracking
├── parallel.py        # Parallel execution helpers
├── pdf.py             # PDF metadata operations
└── progress.py        # Progress tracking

scrape_archipelago_aaa/  # Shared archive.org account scraper package
├── _download.py       # Download + metadata embed (PDF/EPUB)
├── _output.py         # Output formatting
└── _search.py         # Search functionality
```

## Scripts

| Script | Description |
|---|---|
| `scrape_langka_logos.py` | Langka Logos API scraper |
| `scrape_masasilam.py` | MasasilaM scraper |
| `scrape_kabe.py` | Kacabenggala scraper |
| `scrape_kemendikdasmen.py` | Kemendikdasmen scraper |
| `scrape_archipelago_aaa.py` | Archive.org account scraper (parameterized) |
| `scrape_bajak_archive_library.py` | Archive.org `@bajak_archive_library` |
| `scrape_bebaskanbuku.py` | Archive.org `@bebaskanbuku` |
| `scrape_sedane.py` | Archive.org `@sedane` |
| `scrape_pustaka_merdeka_sopi.py` | Archive.org `@pustaka_merdeka_sopi` |
| `scrape_kartini_drive.py` | Api Kartini Google Drive scraper |
| `scrape_pussinbed.py` | Pussinbed aggregator |
| `scrape_qiarchive.py` | QiArchive scraper |
| `scrape_pustaka_agraria.py` | Pustaka Agraria Blogger scraper |
| `scrape_koalisiseni.py` | Koalisi Seni research and publications scraper |
| `scrape_sea_anarchist_library.py` | SEA Anarchist Library Bahasa Indonesia scraper (EPUB preferred; per-book Publication→publisher, pubdates, notes→description) |
| `scrape_books.py` | Generic book scraper |
| `pdf_metadata_embed.py` | Embed PDF metadata (Info + XMP) |
| `verify_pdf_metadata.py` | Verify embedded PDF metadata |

## Requirements

This project uses **UV** for Python package management.

- Python: 3.14
- Install: `uv sync`
- Add package: `uv add <package>`
- Update: `uv sync`

## Output

All output goes to `output/`:

```
output/
├── books.json / books.csv              # Langka Logos
├── langka_logos/
├── masasilam/
├── kabe/
├── kemendikdasmen/
├── archipelago_aaa/
├── api_kartini/
├── koalisiseni/
├── sea-anarchist-library/              # books.json / books.csv + files/
└── repositori/
```

## Quick Start

```bash
# Run any script with UV (auto-uses venv)
uv run python scrape_langka_logos.py

# With options
uv run python scrape_langka_logos.py --download-covers --download-docs
uv run python scrape_langka_logos.py --download-docs-with-metadata

# Other scrapers
uv run python scrape_masasilam.py
uv run python scrape_kabe.py
uv run python scrape_kemendikdasmen.py
uv run python scrape_archipelago_aaa.py
uv run python scrape_bajak_archive_library.py
uv run python scrape_bebaskanbuku.py
uv run python scrape_sedane.py
uv run python scrape_kartini_drive.py
uv run python scrape_pussinbed.py
uv run python scrape_qiarchive.py
uv run python scrape_koalisiseni.py
uv run python scrape_sea_anarchist_library.py --fetch-details --embed-metadata
uv run python scrape_books.py

# PDF utilities
uv run python pdf_metadata_embed.py
uv run python verify_pdf_metadata.py
```

## Testing

```bash
uv run pytest tests/
```