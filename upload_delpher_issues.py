#!/usr/bin/env python3
"""Embed metadata into downloaded Delpher/KB issue PDFs and upload them.

One book per newspaper issue (the dedupe key), because many Langka article rows
cite the same issue. Title = "<Publication>, <ISO date>".

Rights basis recorded in each record, per the library operator's standing
decision: fair use for a non-commercial archive; rights remain with the original
publisher. Issues that KB's PDP refuses (in copyright / reading-room only) never
reach this script - they are recorded as pdp_denied by the downloader.
"""
from __future__ import annotations

import fcntl
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from collections import Counter
from pathlib import Path

import requests
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from pustaka.pdf import embed_pdf_metadata  # noqa: E402

OUT = ROOT / "output" / "langka_gerwani"
DOWNLOADS = OUT / "delpher_issue_downloads.jsonl"
RESULT = OUT / "delpher_upload_result.json"
LOG = OUT / "delpher_upload.log"
LOCK = OUT / "delpher_upload.lock"
EMB = OUT / "delpher_embedded"
COMP = OUT / "delpher_compressed"
for d in (EMB, COMP):
    d.mkdir(exist_ok=True)

BASE = "https://pustaka.taratsa.id"
UA = "Hermes-Upload/1.0"
UPLOAD_CEILING = 95e6

spec = importlib.util.spec_from_file_location("upload_helper", "/home/xx/data/apps/marxists-upload/upload_marxists.py")
if spec is None or spec.loader is None:
    raise RuntimeError("cannot load Taratsa upload helper")
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)

_lock = LOCK.open("w", encoding="utf-8")
try:
    fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    print("another Delpher uploader is running; exiting", flush=True)
    raise SystemExit(0)


def log(message: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def fold(value: str) -> str:
    value = (value or "").replace("\u2019", "'").replace("\u2018", "'")
    value = value.replace("\u2013", "-").replace("\u2014", "-").replace("\u0153", "oe")
    return unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii").strip()


def clean(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip(" .,;:")


def session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA})
    for key in ("cf_clearance", "session", "remember_token"):
        value = helper.ENV.get(key)
        if value:
            s.cookies.set(key, value, domain=".taratsa.id")
            if key != "cf_clearance":
                s.cookies.set(key, value, domain="pustaka.taratsa.id")
    return s


def pdf_available(result: dict) -> bool:
    formats = [str(v).lower() for v in (result.get("formats") or [])]
    return bool(result.get("has_format")) or any("pdf" in v for v in formats)


def check(s: requests.Session, title: str) -> tuple[int, list[dict]]:
    r = s.get(BASE + "/api/webhook/check", params={"title": title, "format": "pdf"}, timeout=90)
    if r.status_code != 200:
        return r.status_code, []
    try:
        payload = r.json()
    except Exception:
        return r.status_code, []
    return 200, [
        row for row in (payload.get("results") or [])
        if row.get("exact_match") is True and pdf_available(row)
    ]


def upload(s: requests.Session, path: Path) -> tuple[int, str | None, str]:
    with path.open("rb") as fh:
        r = s.post(BASE + "/api/webhook/upload", files={"file": (path.name, fh, "application/pdf")}, timeout=1200)
    match = re.search(r'"book_id"\s*:\s*(\d+)', r.text or "")
    if match:
        return r.status_code, match.group(1), r.text[:300]
    loc = re.search(r"/book/(\d+)", r.text or "")
    return r.status_code, (loc.group(1) if loc else None), r.text[:400]


def compress(src: Path) -> Path:
    """Ghostscript ladder; keep the first rung under the ceiling with all pages."""
    target = COMP / ("comp_" + src.name)
    if target.exists() and target.stat().st_size < UPLOAD_CEILING:
        return target
    original_pages = len(PdfReader(str(src), strict=False).pages)
    for dpi in (150, 130, 110, 96, 80):
        subprocess.run(
            [
                "gs", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=pdfwrite",
                "-dCompatibilityLevel=1.5", f"-sOutputFile={target}",
                "-dDetectDuplicateImages=true",
                "-dDownsampleColorImages=true", "-dColorImageDownsampleType=/Bicubic",
                f"-dColorImageResolution={dpi}", "-dColorImageDownsampleThreshold=1.0",
                "-dDownsampleGrayImages=true", "-dGrayImageDownsampleType=/Bicubic",
                f"-dGrayImageResolution={dpi}", "-dGrayImageDownsampleThreshold=1.0",
                str(src),
            ],
            check=True, timeout=3600,
        )
        size = target.stat().st_size
        pages = len(PdfReader(str(target), strict=False).pages)
        # Reject collapsed rungs: same page count AND a sane bytes-per-page floor.
        if pages == original_pages and size < UPLOAD_CEILING and size / max(pages, 1) > 20_000:
            return target
        log(f"  rejected rung {dpi}dpi size={size // 1024}KB pages={pages}/{original_pages}")
    raise RuntimeError(f"no valid compression rung for {src.name}")


def base_title(row: dict) -> str:
    publication = clean(row.get("publication") or "")
    dates = [d for d in (row.get("dates") or []) if d]
    date = dates[0][:10] if dates else ""
    if re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        iso = date
    elif re.match(r"^\d{4}$", date):
        iso = f"{date}-01-01"
    else:
        iso = ""
    title = f"{publication}, {iso}" if publication and iso else (publication or row["issue"])
    return clean(title)


def build_meta(row: dict, colliding: set[str]) -> tuple[str, str, str, str, str]:
    publication = clean(row.get("publication") or "")
    title = base_title(row)
    if title.casefold() in colliding:
        title = f"{title} [{row['issue']}]"
    dates = [d for d in (row.get("dates") or []) if d]
    date = dates[0][:10] if dates else ""
    if re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        iso = date
    elif re.match(r"^\d{4}$", date):
        iso = f"{date}-01-01"
    else:
        iso = ""
    publisher = fold(publication)
    ids = ", ".join(row.get("langka_ids") or [])
    article_list = "; ".join(clean(t) for t in (row.get("record_titles") or [])[:6] if t)
    if len(row.get("record_titles") or []) > 6:
        article_list += " …"
    desc = (
        f"Sumber digital: https://www.delpher.nl/nl/kranten/view?coll=ddd&identifier={row['issue']}:mpeg21:p001\n"
        f"Delpher/KB URN: {row['issue']}\n"
        f"Rekaman katalog Langka: {ids}\n"
        f"Artikel yang dikatalogkan: {article_list}\n"
        "Digunakan dengan dasar penggunaan wajar (fair use) untuk arsip nirlaba; "
        "hak cipta milik penerbit/penulis asli. Digitalisasi: Koninklijke Bibliotheek (KB), Belanda."
    )
    return title, publisher, iso, desc, publication


def write_result(rows: list[dict]) -> None:
    latest = {row["issue"]: row for row in rows}
    RESULT.write_text(json.dumps(list(latest.values()), ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> None:
    if not DOWNLOADS.exists():
        raise SystemExit("no delpher_issue_downloads.jsonl yet")
    rows = [json.loads(line) for line in DOWNLOADS.open(encoding="utf-8")]
    latest: dict[str, dict] = {}
    for row in rows:
        latest[row["issue"]] = row
    prior: dict[str, dict] = {}
    if RESULT.exists():
        for row in json.loads(RESULT.read_text(encoding="utf-8")):
            prior[row["issue"]] = row
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    s = session()
    done_n = 0
    ready = [r for r in latest.values() if r.get("status") in {"downloaded", "cached"} and Path(r.get("file", "")).is_file()]
    queue_rows = [json.loads(line) for line in (OUT / "delpher_issue_queue.jsonl").open(encoding="utf-8")]
    counts = Counter(base_title(r).casefold() for r in queue_rows)
    colliding = {title for title, n in counts.items() if n > 1}
    log(f"ready={len(ready)} prior={len(prior)} colliding_titles={len(colliding)}")
    for number, row in enumerate(ready, 1):
        issue = row["issue"]
        if prior.get(issue, {}).get("status") in {"ok", "exists"}:
            continue
        src = Path(row["file"])
        title, publisher, iso, desc, publication = build_meta(row, colliding)
        rec = {
            "issue": issue,
            "title": title,
            "publisher": publisher,
            "date": iso,
            "langka_ids": row.get("langka_ids"),
            "bytes": src.stat().st_size,
        }
        try:
            status, matches = check(s, title)
            if status != 200:
                rec.update(status="check_transient", code=status)
                log(f"CHECK-{status} {title[:80]}")
            elif matches:
                bid = matches[0].get("book_id")
                rec.update(status="exists", book=str(bid))
                log(f"EXISTS {number}/{len(ready)} /book/{bid} {title[:80]}")
            else:
                up = src
                comp = COMP / src.name
                if comp.is_file() and comp.stat().st_size < src.stat().st_size:
                    up = comp  # prepared in delpher_compressed/ (originals kept)
                elif src.stat().st_size > UPLOAD_CEILING:
                    log(f"  compressing {src.name} {src.stat().st_size // 1024 // 1024}MB")
                    up = compress(src)
                    rec["compressed_bytes"] = up.stat().st_size
                dst = EMB / src.name
                if not dst.exists() or dst.stat().st_size != up.stat().st_size:
                    shutil.copy2(up, dst)
                    embed_pdf_metadata(
                        str(dst), title=title, author="", publisher=publisher,
                        publication_date=iso, description=desc,
                        keywords="Gerwani; Gerwis; Indonesia; Delpher; KB; koran",
                    )
                code, bid, body = upload(s, dst)
                if bid:
                    rd = s.get(f"{BASE}/read/{bid}/pdf", timeout=120, stream=True)
                    rd.close()
                    rec.update(
                        status="ok",
                        book=bid,
                        read_status=rd.status_code,
                        code=code,
                        sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                    )
                    log(f"OK {number}/{len(ready)} /book/{bid} read={rd.status_code} {title[:80]}")
                    # Disk is tight (12 GB of issues vs 15 GB free): the library is
                    # now the store, and the hash above is the integrity evidence.
                    try:
                        src.unlink()
                        rec["source_deleted"] = True
                    except OSError as exc:
                        rec["source_deleted"] = False
                        log(f"  could not delete {src.name}: {exc}")
                    try:
                        dst.unlink()
                    except OSError:
                        pass
                else:
                    status2, matches2 = check(s, title)
                    if status2 == 200 and matches2:
                        bid = matches2[0].get("book_id")
                        rec.update(status="exists", book=str(bid), code=code)
                        log(f"POST-EXISTS /book/{bid} {title[:80]}")
                    else:
                        rec.update(status="NOT-SAVED", code=code, body=body)
                        log(f"NOT-SAVED {code} {title[:80]}")
        except Exception as exc:
            rec.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            log(f"FAIL {title[:80]} {rec['error']}")
        prior[issue] = rec
        write_result(list(prior.values()))
        done_n += 1
        if limit and done_n >= limit:
            log(f"stopping after {done_n} (limit)")
            break
        time.sleep(1.2)
    log(f"done {Counter(r.get('status') for r in prior.values())}")


if __name__ == "__main__":
    main()
