# Architecture Snapshot

## Repository Map

| Module | Language | Symbols | Exported |
|--------|----------|---------|----------|
| `.` | python | 190 | 74 |
| `.pydeps` | python | 34 | 2 |
| `.pydeps/pypdf` | python | 531 | 365 |
| `.pydeps/pypdf/_codecs` | python | 3 | 2 |
| `.pydeps/pypdf/_crypt_providers` | python | 46 | 40 |
| `.pydeps/pypdf/_text_extraction` | python | 6 | 6 |
| `.pydeps/pypdf/_text_extraction/_layout_mode` | python | 35 | 31 |
| `.pydeps/pypdf/annotations` | python | 27 | 14 |
| `.pydeps/pypdf/generic` | python | 222 | 170 |
| `pustaka` | python | 41 | 28 |
| `scrape_archipelago_aaa` | python | 18 | 10 |
| `scrape_hyphen_hyphenation` | python | 23 | 11 |
| `scrape_kontras` | python | 36 | 20 |
| `scrape_pustaka_budaya` | python | 24 | 17 |
| `scripts` | python | 2 | 2 |

## Extraction Quality

- Files parsed: **89** / 6738 seen (20 file(s) + 12 directory tree(s) skipped by ignore globs)
- Parse errors: 0
- Cross-repo analysis: not run (single-repo snapshot — append client/backend repos to enable unused-routes and coverage)

## Architecture Pattern

_No specific architecture pattern detected._

## Entry Points

- **handler**: `.pydeps/pypdf/_text_extraction/__init__.handle_tj` (.pydeps/pypdf/_text_extraction/__init__.py)
- **main**: `scrape_archipelago_aaa.main` (scrape_archipelago_aaa.py)
- **main**: `scrape_books.main` (scrape_books.py)
- **main**: `scrape_hyphen_hyphenation.main` (scrape_hyphen_hyphenation.py)
- **main**: `scrape_kabe.main` (scrape_kabe.py)
- **main**: `scrape_kartini_drive.main` (scrape_kartini_drive.py)
- **main**: `scrape_kemendikdasmen.main` (scrape_kemendikdasmen.py)
- **main**: `scrape_kontras.main` (scrape_kontras.py)
- **main**: `scrape_masasilam.main` (scrape_masasilam.py)
- **main**: `scrape_nonviolent_conflict.main` (scrape_nonviolent_conflict.py)
- **main**: `scrape_perempuan.main` (scrape_perempuan.py)
- **main**: `scrape_pussinbed.main` (scrape_pussinbed.py)
- **main**: `scrape_pustaka_agraria.main` (scrape_pustaka_agraria.py)
- **main**: `scrape_pustaka_budaya.main` (scrape_pustaka_budaya.py)
- **main**: `scrape_qiarchive.main` (scrape_qiarchive.py)
- **main**: `scripts/migrate_print_to_logging.main` (scripts/migrate_print_to_logging.py)
- **main**: `verify_pdf_metadata.main` (verify_pdf_metadata.py)

## Dependency Rules

- `.` -> `pustaka`
- `.` -> `scrape_archipelago_aaa`
- `.` -> `scrape_hyphen_hyphenation`
- `.` -> `scrape_kontras`
- `.` -> `scrape_pustaka_budaya`
- `.pydeps/pypdf/_crypt_providers` -> `.pydeps/pypdf`
- `.pydeps/pypdf/_text_extraction/_layout_mode` -> `.pydeps/pypdf/_text_extraction`
- `.pydeps/pypdf/_text_extraction/_layout_mode` -> `.pydeps/pypdf/generic`
- `.pydeps/pypdf/_text_extraction` -> `.pydeps/pypdf/generic`
- `.pydeps/pypdf/annotations` -> `.pydeps/pypdf/generic`
- `.pydeps/pypdf/generic` -> `.pydeps/pypdf/_codecs`
- `.pydeps/pypdf/generic` -> `.pydeps/pypdf/annotations`
- `.pydeps/pypdf` -> `.pydeps/pypdf/_codecs`
- `.pydeps/pypdf` -> `.pydeps/pypdf/_crypt_providers`
- `.pydeps/pypdf` -> `.pydeps/pypdf/_text_extraction`
- `.pydeps/pypdf` -> `.pydeps/pypdf/generic`
- `pustaka` -> `.pydeps/pypdf/generic`
- `pustaka` -> `.pydeps/pypdf`
- `scrape_archipelago_aaa` -> `pustaka`
- `scrape_archipelago_aaa` -> `scrape_archipelago_aaa`
- `scrape_hyphen_hyphenation` -> `pustaka`
- `scrape_hyphen_hyphenation` -> `scrape_hyphen_hyphenation`
- `scrape_kontras` -> `pustaka`
- `scrape_kontras` -> `scrape_kontras`
- `scrape_pustaka_budaya` -> `pustaka`
- `scrape_pustaka_budaya` -> `scrape_pustaka_budaya`

## Critical Modules

| Module | Fan-In | Fan-Out | Criticality |
|--------|--------|---------|-------------|
| `pustaka` | 69 | 2 | high |
| `.` | 0 | 63 | high |
| `.pydeps/pypdf/generic` | 21 | 22 | high |
| `.pydeps/pypdf` | 3 | 20 | high |
| `.pydeps/pypdf/annotations` | 20 | 2 | high |
| `scrape_kontras` | 6 | 11 | high |
| `scrape_pustaka_budaya` | 7 | 8 | high |
| `scrape_hyphen_hyphenation` | 7 | 7 | high |
| `scrape_archipelago_aaa` | 6 | 6 | high |
| `.pydeps/pypdf/_text_extraction` | 4 | 1 | medium |

## How to Add a Feature

General guidance:

1. Identify the appropriate module/package for the feature
2. Follow existing patterns in the codebase
3. Keep dependencies flowing in one direction
4. Add appropriate exports for cross-module usage
5. Wire the feature in the entry point

---

*Generated at 2026-09-08T19:49:57Z in 1m26.407263583s. 2096 facts, 68 insights.*
