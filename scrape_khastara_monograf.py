#!/usr/bin/env python3
"""Build a metadata manifest for the Khastara (Perpusnas) Monograf collection.

Source: https://khastara.perpusnas.go.id/koleksi-digital/?worksheet=Monograf
Backend: khastara-api.perpusnas.go.id (JSON), fetched from inside an
authenticated browser session because the public host sits behind a
Cloudflare challenge.

This script is OFFLINE by design. It reads the raw records that were
already fetched (listing rows + per-record detail/files responses) and
normalises them into a manifest. It downloads no PDFs. File download is
gated on a licence decision and is not implemented here.

Inputs (defaults under ~/data/khastara/):
    monograf-rows-raw.json   listing rows (3,459; 3,027 unique catalog_id)
    detail-raw.jsonl         one JSON object per catalog_id:
                             {catalog_id, detail, detail_status,
                              files, files_status}

Outputs (under output/khastara_monograf/):
    books_manifest.json / books_manifest.csv   one row per catalog_id
    metadata_report.json                       completeness + duplicate audit
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from pustaka.manifest import BookRecord, Status, write_manifest
from pustaka.io import write_json

LOG = logging.getLogger(__name__)

SOURCE = "khastara-perpusnas"
SOURCE_URL = "https://khastara.perpusnas.go.id/koleksi-digital/?worksheet=Monograf"
PUBLISHER_DEFAULT = "Perpustakaan Nasional Republik Indonesia"
OUT_DIR = "output/khastara_monograf"

# Rights text as published on the record's "Hak Akses" tab
# (khastara.perpusnas.go.id/koleksi-digital/detail/?id=<catalog_id>).
RIGHTS_DIGITAL_IMAGE = (
    "CC BY-NC-ND 4.0. Citra digital naskah kuno dan koleksi langka disediakan oleh "
    "Perpustakaan Nasional RI (Perpusnas). Atribusi wajib: \"Hak Cipta Perpustakaan "
    "Nasional Republik Indonesia / Courtesy of the National Library of Indonesia\". "
    "Nonkomersial; tidak boleh diubah, diedit, diadaptasi, atau dijadikan karya turunan; "
    "tanda air tidak boleh dihilangkan."
)
RIGHTS_SOURCE_URL = "https://khastara.perpusnas.go.id/koleksi-digital/detail/"

DEFAULT_ROWS = Path("output/khastara_monograf/inputs/monograf-rows-raw.json")
DEFAULT_DETAIL = Path("output/khastara_monograf/inputs/detail-raw.jsonl")

# Matches the trailing statement of responsibility the catalogue appends to
# titles, e.g. "Judul / oleh, Penulis" or "Judul / Penulis".
_SOR_RE = re.compile(r"\s*/\s*(?:oleh|by|editor|ed\.?|penyunting)?[,:]?\s*.*$", re.IGNORECASE)
_TRAILING_PUNCT_RE = re.compile(r"[\s:;,/.]+$")
_WS_RE = re.compile(r"\s+")

LANG_NAMES = {
    "ind": "Indonesia", "dut": "Belanda", "jav": "Jawa", "eng": "Inggris",
    "ger": "Jerman", "fre": "Prancis", "may": "Melayu", "sun": "Sunda",
    "ara": "Arab", "spa": "Spanyol", "ita": "Italia",
}


def clean_text(value: Any) -> str:
    """Collapse whitespace and strip; treat None / 'None' / '' as empty."""
    if value is None:
        return ""
    s = str(value).strip()
    if s.lower() in ("none", "null", "-"):
        return ""
    return _WS_RE.sub(" ", s)


def split_title(raw: str) -> Tuple[str, str]:
    """Return (title, statement_of_responsibility) from a catalogue title."""
    raw = clean_text(raw)
    if " / " not in raw and not raw.endswith(" /"):
        return _TRAILING_PUNCT_RE.sub("", raw), ""
    head, _, tail = raw.partition(" / ")
    sor = clean_text(tail)
    return _TRAILING_PUNCT_RE.sub("", clean_text(head)), sor


def clean_year(raw: Any) -> str:
    """Pull a 4-digit year out of values like '2005.', '[19-?]', '1868; [a.n]'."""
    s = clean_text(raw)
    m = re.search(r"(1[5-9]\d\d|20\d\d)", s)
    return m.group(1) if m else ""


def year_is_approximate(raw: Any) -> bool:
    s = clean_text(raw)
    return "[" in s or "?" in s or "s.a" in s.lower()


def normalise_language(code: Any, names: Any) -> Tuple[str, str]:
    code = clean_text(code)
    if isinstance(names, list) and names:
        name = ", ".join(clean_text(n) for n in names if clean_text(n))
    else:
        name = clean_text(names)
    if not name and code:
        name = LANG_NAMES.get(code, "")
    return code, name


def _cover_url(raw: Any) -> str:
    s = clean_text(raw)
    return s if s.startswith("http") else ""


def build_record(detail: Dict[str, Any], listing: Dict[str, Any]) -> Dict[str, Any]:
    """Merge the detail record over the listing row and normalise fields."""
    merged = {**listing, **{k: v for k, v in detail.items() if v not in (None, "")}}
    title, sor = split_title(merged.get("title", ""))
    author = clean_text(merged.get("author"))
    lang_code, lang_name = normalise_language(merged.get("language_code"), merged.get("language_name"))
    year_raw = merged.get("publish_year")
    return {
        "catalog_id": clean_text(merged.get("catalog_id")),
        "control_number": clean_text(merged.get("control_number")),
        "bib_id": clean_text(merged.get("bib_id")),
        "title": title,
        "statement_of_responsibility": sor,
        "author": author,
        "publisher": clean_text(merged.get("publisher")),
        "publish_location": clean_text(merged.get("publish_location")),
        "publish_year": clean_year(year_raw),
        "publish_year_raw": clean_text(year_raw),
        "year_approximate": year_is_approximate(year_raw),
        "physical_description": clean_text(merged.get("deskripsi_fisik")),
        "subject": clean_text(merged.get("subject")),
        "ddc": clean_text(merged.get("ddc")),
        "call_number": clean_text(merged.get("call_number")),
        "language_code": lang_code,
        "language_name": lang_name,
        "abstract": " ".join(clean_text(a) for a in (merged.get("list_abstraksi") or []) if clean_text(a)),
        "location": ", ".join(clean_text(x) for x in (merged.get("list_lokasi") or []) if clean_text(x)),
        "worksheet_name": clean_text(merged.get("worksheet_name")),
        "cover_url": _cover_url(merged.get("cover_utama")),
        "digital_content_count": int(merged.get("konten_digital_count") or 0),
        "view_count": int(merged.get("view_count") or 0),
        "download_count": int(merged.get("download_count") or 0),
        "create_date": clean_text(merged.get("create_date")),
        "last_update_date": clean_text(merged.get("last_update_date")),
        "source_url": SOURCE_URL,
    }


def completeness(records: List[Dict[str, Any]], fields: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    total = len(records) or 1
    out = {}
    for f in fields:
        empty = sum(1 for r in records if not r.get(f) and r.get(f) != 0)
        out[f] = {"empty": empty, "filled": len(records) - empty, "pct_filled": round(100 * (len(records) - empty) / total, 1)}
    return out


def load_inputs(rows_path: Path, detail_path: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, int]]:
    listing = json.loads(rows_path.read_text(encoding="utf-8"))
    details: Dict[str, Dict[str, Any]] = {}
    stats = Counter()
    if detail_path.exists():
        for line in detail_path.open(encoding="utf-8"):
            if not line.strip():
                continue
            rec = json.loads(line)
            stats["detail_rows"] += 1
            cid = str(rec.get("catalog_id"))
            if rec.get("detail_status") != 200:
                stats["detail_non_200"] += 1
                continue
            body = rec.get("detail") or {}
            data = (body.get("data") or {}).get("detail") if isinstance(body, dict) else None
            if not isinstance(data, dict):
                stats["detail_unparseable"] += 1
                continue
            details[cid] = data
            files = rec.get("files") if isinstance(rec.get("files"), dict) else {}
            files_list = ((files.get("data") or {}).get("files")) or []
            details[cid]["_files"] = files_list
            if rec.get("files_status") != 200:
                stats["files_non_200"] += 1
    return listing, details, dict(stats)


def group_duplicates(listing: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in listing:
        groups[str(row.get("catalog_id"))].append(row)
    return {k: v for k, v in groups.items() if len(v) > 1}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rows", type=Path, default=DEFAULT_ROWS)
    ap.add_argument("--detail", type=Path, default=DEFAULT_DETAIL)
    ap.add_argument("--out-dir", default=OUT_DIR)
    ap.add_argument("--log-level", default="INFO")
    args = ap.parse_args(argv)
    logging.basicConfig(level=args.log_level, format="%(levelname)s %(message)s")

    listing, details, load_stats = load_inputs(args.rows, args.detail)
    LOG.info("listing rows=%d, detail records=%d, load=%s", len(listing), len(details), load_stats)

    by_id_listing = {}
    for row in listing:  # first occurrence wins for the listing side
        by_id_listing.setdefault(str(row.get("catalog_id")), row)

    dups = group_duplicates(listing)
    records: List[Dict[str, Any]] = []
    missing_detail: List[str] = []
    for cid, lrow in by_id_listing.items():
        d = details.get(cid)
        if d is None:
            missing_detail.append(cid)
        rec = build_record(d or {}, lrow)
        rec["_files"] = (d or {}).get("_files", [])
        rec["duplicate_listing_rows"] = len(dups.get(cid, [])) or 1
        records.append(rec)

    # Per-record file metadata (PDFs). Nothing is downloaded here.
    for rec in records:
        files = rec.pop("_files", [])
        pdfs = [f for f in files if f.get("konten_type") == "pdf"]
        rec["file_count"] = len(files)
        rec["pdf_count"] = len(pdfs)
        rec["pdf_urls"] = [f.get("public_file_url") for f in pdfs if f.get("public_file_url")]
        rec["pdf_size"] = "; ".join(f.get("all_file_size", "") for f in pdfs)
        rec["rights"] = RIGHTS_DIGITAL_IMAGE
        rec["rights_url"] = RIGHTS_SOURCE_URL

    fields = [
        "title", "author", "publisher", "publish_year", "publish_location",
        "physical_description", "subject", "ddc", "call_number", "language_name",
        "cover_url", "control_number", "bib_id",
    ]
    report = {
        "source": SOURCE_URL,
        "listing_rows": len(listing),
        "unique_catalog_ids": len(by_id_listing),
        "duplicate_catalog_ids": len(dups),
        "duplicate_extra_rows": sum(len(v) - 1 for v in dups.values()),
        "detail_records_loaded": len(details),
        "missing_detail_count": len(missing_detail),
        "load_stats": load_stats,
        "completeness": completeness(records, fields),
        "records_with_pdf": sum(1 for r in records if r["pdf_count"]),
    }

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    manifest_rows = []
    for rec in records:
        manifest_rows.append(BookRecord(
            slug=f"{SOURCE}-{rec['catalog_id']}",
            title=rec["title"],
            author=rec["author"],
            status=Status.SKIPPED,  # metadata only: no file downloaded
            file_path=None,
            source_url=SOURCE_URL,
            extra={k: v for k, v in rec.items() if k not in ("title", "author")},
        ))
    write_manifest(manifest_rows, out_dir=str(out))
    write_json(str(out / "metadata_report.json"), report)
    LOG.info("wrote %d records to %s", len(records), out)
    LOG.info("completeness: %s", {k: v["pct_filled"] for k, v in report["completeness"].items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
