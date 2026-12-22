# Langka catalogue harvest and Pustaka parity tools

These scripts harvest the public Langka item-page metadata from sitemap-listed
`/i/<id>` pages, index Pustaka's OPDS catalogue, and compare titles locally.
They do not download Langka's gated `/baca`, `/teks`, `/pdf`, `/alat`, or
`/transkripsi` routes.

## Prerequisites

Run from the repository's project environment; `requests` is required. The
harvest scripts use a descriptive Pustaka Taratsa user-agent and read Langka's
`robots.txt` before fetching records. `sweep_parallel.py` defaults to a shared
4 requests/second rate with four workers. Set `LANGKA_RATE` and
`LANGKA_WORKERS` to tune it; it halves the rate on 429 and gradually recovers
after five minutes without another 429. It stops on 403.

## Run

```sh
# Harvest public Langka item metadata (resumes from items.jsonl)
python sweep_parallel.py

# Build the local Pustaka OPDS title index (30 entries per page)
python build_pustaka_index.py

# Compare harvested Langka titles against that index
python parity.py
```

The single-worker `sweep.py` is retained as a conservative alternative. Both
harvesters append to `items.jsonl`; use only one at a time because they share a
file lock. The scripts derive their data directory from their own location, so
the directory can be copied or cloned without editing absolute paths.

## Data and privacy

All generated outputs in this directory (`items.jsonl`, `pustaka_index.jsonl`,
`parity.jsonl`, logs, cached sitemap XML, and lock files) are local runtime data
and are intentionally not tracked by Git. Only these scripts and this README
should be committed. Harvested metadata includes catalogue descriptions and
source identifiers; review and deduplicate it separately before any reuse or
publication.
