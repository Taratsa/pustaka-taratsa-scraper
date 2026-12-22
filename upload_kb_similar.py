#!/usr/bin/env python3
"""Upload the KB/Delpher issues downloaded by download_kb_similar.py.

Rules:
- one book per newspaper issue (dedupe key)
- title "<Publication>, <ISO date>" (same shape as the Gerwani Delpher batch);
  title collision within this batch gets a " [coll]" suffix
- metadata embedded in the PDF: no Langka IDs anywhere (operator rule), the
  only URL is the KB resolver URN link (source host)
- anonymous /download/<id>/pdf verification (the uploader's cookies 403 it);
  %PDF- magic required; source file deleted only after verification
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

OUT = ROOT / "output" / "langka_similar" / "kb"
DOWNLOADS = OUT / "downloads.jsonl"
META = ROOT / "output" / "langka_similar" / "kb_issue_meta.json"
RESULT = OUT / "upload_result.json"
LOG = OUT / "upload.log"
LOCK = OUT / "upload.lock"
EMB = OUT / "embedded"
COMP = OUT / "compressed"
for d in (EMB, COMP):
    d.mkdir(exist_ok=True)

BASE = "https://pustaka.taratsa.id"
UA = "Hermes-Upload/1.0"
CEILING = 95e6

spec = importlib.util.spec_from_file_location(
    "upload_helper", "/home/xx/data/apps/marxists-upload/upload_marxists.py")
if spec is None or spec.loader is None:
    raise SystemExit("cannot load helper")
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)

_lock = LOCK.open("w", encoding="utf-8")
try:
    fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    print("another KB uploader is running; exiting", flush=True)
    raise SystemExit(0)


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def fold(v: str) -> str:
    v = (v or "").replace("\u2019", "'").replace("\u2018", "'").replace("\u2013", "-")
    v = v.replace("\u2014", "-").replace("\u0153", "oe")
    return unicodedata.normalize("NFKD", v).encode("ascii", "ignore").decode("ascii").strip()


def clean(v: str) -> str:
    return re.sub(r"\s+", " ", v or "").strip(" .,;:")


def session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = UA
    for k in ("cf_clearance", "session", "remember_token"):
        v = helper.ENV.get(k)
        if v:
            s.cookies.set(k, v, domain=".taratsa.id")
            if k != "cf_clearance":
                s.cookies.set(k, v, domain="pustaka.taratsa.id")
    return s


def verify(bid: str) -> tuple[int, str]:
    a = requests.Session()
    a.headers["User-Agent"] = UA
    r = a.get(f"{BASE}/download/{bid}/pdf", timeout=300, stream=True)
    head = next(r.iter_content(8), b"") if r.status_code == 200 else b""
    r.close()
    return r.status_code, ("pdf" if head.startswith(b"%PDF-") else "not-pdf")


def check(s: requests.Session, title: str) -> tuple[int, list[dict]]:
    r = s.get(BASE + "/api/webhook/check", params={"title": title, "format": "pdf"}, timeout=90)
    if r.status_code != 200:
        return r.status_code, []
    try:
        return 200, [x for x in r.json().get("results", [])
                     if x.get("exact_match") is True and (x.get("has_format") or "PDF" in (x.get("formats") or []))]
    except Exception:
        return 500, []


def compress(src: Path) -> Path:
    """Ghostscript derivative for EVERY file (no minimum-size threshold).

    Returns the derivative path, or src itself when no rung yields a smaller
    same-page-count PDF (GS sometimes inflates text-heavy files) or when gs
    fails on a malformed file.
    """
    target = COMP / src.name
    orig_size = src.stat().st_size
    pages0 = len(PdfReader(str(src), strict=False).pages)
    if target.exists():
        try:
            if (target.stat().st_size < orig_size
                    and len(PdfReader(str(target), strict=False).pages) == pages0):
                return target
        except Exception:
            pass
    # Rung 0: mutool (seconds). Lossless cleanup, plus colour/gray image
    # subsample+JPEG when the file has non-bitonal images. KB scans are mostly
    # CCITT G4 bilevel, where gs re-encodes to gray and INFLATES (2x) after
    # minutes of work, so gs is only tried when mutool found non-bitonal images.
    has_gray = True
    try:
        info = subprocess.run(["mutool", "info", "-I", str(src)], capture_output=True,
                              text=True, timeout=300).stdout
        has_gray = any(("1bpc" not in ln) for ln in info.splitlines()
                       if "[" in ln and "]" in ln and "x" in ln)
    except Exception:
        pass
    mu_variants = [["-gggg", "-Z", "-z"]]
    if has_gray:
        mu_variants.insert(0, ["-gggg", "-Z", "-z", "-i", "-f",
                               "--color-image-subsample-method", "average",
                               "--gray-image-subsample-method", "average",
                               "--color-image-subsample-dpi", "150,150",
                               "--gray-image-subsample-dpi", "150,150",
                               "--color-image-recompress-method", "jpeg:60",
                               "--gray-image-recompress-method", "jpeg:60"])
    best = None
    for opts in mu_variants:
        try:
            subprocess.run(["mutool", "clean", *opts, str(src), str(target)],
                           check=True, capture_output=True, timeout=600)
            size = target.stat().st_size
            pages = len(PdfReader(str(target), strict=False).pages)
        except Exception as exc:
            log(f"  mutool failed {type(exc).__name__}: {str(exc)[:80]}")
            continue
        if pages == pages0 and 4096 <= size < orig_size and size < CEILING:
            if best is None or size < best[0]:
                best = (size, target.read_bytes())
    if best is not None:
        target.write_bytes(best[1])
        log(f"  mutool {orig_size // 1024}KB -> {best[0] // 1024}KB gray={has_gray}")
        return target
    # Ghostscript step removed: KB scans are CCITT bilevel or ~75 dpi JPEG;
    # gs inflates both (up to 2x) after minutes of CPU. mutool is the only rung.
    target.unlink(missing_ok=True)
    log(f"  compress fallback (mutool no gain; gs skipped by design): {src.name}")
    return src

    for dpi in (150, 96, 60):
        try:
            subprocess.run(
                ["gs", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=pdfwrite",
                 "-dCompatibilityLevel=1.5", f"-sOutputFile={target}",
                 "-dDetectDuplicateImages=true", "-dPDFSETTINGS=/ebook",
                 f"-dColorImageResolution={dpi}", f"-dGrayImageResolution={dpi}",
                 f"-dMonoImageResolution={dpi}", str(src)],
                check=True, timeout=600)
        except Exception as exc:
            log(f"  rung {dpi} failed {type(exc).__name__}: {str(exc)[:80]}")
            continue
        if not target.exists():
            continue
        size = target.stat().st_size
        try:
            pages = len(PdfReader(str(target), strict=False).pages)
        except Exception:
            pages = -1
        if pages == pages0 and 4096 <= size < orig_size and size < CEILING:
            return target
        log(f"  rung {dpi} rejected size={size // 1024}KB pages={pages}/{pages0}")
    target.unlink(missing_ok=True)
    log(f"  compress fallback: no smaller valid rung for {src.name}")
    return src


def main() -> None:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    meta = json.loads(META.read_text(encoding="utf-8"))
    latest: dict[str, dict] = {}
    for line in DOWNLOADS.open(encoding="utf-8"):
        r = json.loads(line)
        latest[r["issue"]] = r
    prior: dict[str, dict] = {}
    if RESULT.exists():
        prior = {r["issue"]: r for r in json.loads(RESULT.read_text(encoding="utf-8"))}
    ready = [r for r in latest.values()
             if r.get("status") in {"downloaded", "cached"} and Path(r.get("file", "")).is_file()]
    # collisions: same title inside this batch
    counts = Counter()
    for r in ready:
        m = meta.get(r["issue"])
        if m:
            counts[f"{clean(m['publication'])}, {m['dates'][0][:10]}".casefold()] += 1
    log(f"ready={len(ready)} prior={len(prior)}")
    # Re-verify any upload whose anonymous download check failed transiently
    for issue, rec in prior.items():
        if rec.get("status") == "verify_pending" or (
                rec.get("status") == "ok" and rec.get("served") not in (None, "pdf")):
            code, kind = verify(rec.get("book", ""))
            if code == 200 and kind == "pdf":
                rec.update(status="ok", download_status=code, served=kind)
                log(f"REVERIFIED /book/{rec['book']} {rec.get('title', '')[:70]}")
                f = Path(latest.get(issue, {}).get("file", ""))
                if f.is_file():
                    f.unlink(missing_ok=True)
    if prior:
        RESULT.write_text(json.dumps(list(prior.values()), ensure_ascii=False, indent=1),
                          encoding="utf-8")
    s = session()
    n_done = 0
    for n, row in enumerate(ready, 1):
        issue = row["issue"]
        if prior.get(issue, {}).get("status") in {"ok", "exists"}:
            continue
        m = meta.get(issue) or {}
        pub = clean(m.get("publication") or "")
        iso = (m.get("dates") or [""])[0][:10]
        title = f"{pub}, {iso}" if pub and iso else (pub or issue)
        if counts[f"{pub}, {iso}".casefold()] > 1:
            title = f"{title} [{issue.split(':')[1]}]"
        rec = {"issue": issue, "title": title, "bytes": row.get("bytes")}
        try:
            status, hits = check(s, title)
            if status != 200:
                rec.update(status="check_transient", code=status)
                log(f"CHECK-{status} {title[:80]}")
            elif hits:
                rec.update(status="exists", book=str(hits[0].get("book_id")))
                log(f"EXISTS {n}/{len(ready)} /book/{hits[0].get('book_id')} {title[:70]}")
            else:
                src = Path(row["file"])
                up = compress(src)  # compress EVERY file, no minimum size
                if up != src:
                    rec["compressed_bytes"] = up.stat().st_size
                dst = EMB / src.name
                if not dst.exists() or dst.stat().st_size != up.stat().st_size:
                    shutil.copy2(up, dst)
                    desc = (
                        f"Sumber digital: https://resolver.kb.nl/resolve?urn={issue}:pdf\n"
                        f"Issue KB/Delpher URN: {issue}\n"
                        f"Artikel yang dikatalogkan: {'; '.join(t for t in (m.get('titles') or [])[:4] if t)}\n"
                        "Digunakan dengan dasar penggunaan wajar (fair use) untuk arsip nirlaba; "
                        "hak cipta milik penerbit/penulis asli. Digitalisasi: Koninklijke Bibliotheek (KB), Belanda."
                    )
                    embed_pdf_metadata(str(dst), title=title, author="", publisher=fold(pub)[:200],
                                       publication_date=iso, description=desc,
                                       keywords="Delpher; KB; koran; Indonesia; kolonial")
                with dst.open("rb") as fh:
                    resp = s.post(BASE + "/api/webhook/upload",
                                  files={"file": (dst.name, fh, "application/pdf")}, timeout=1500)
                mm = re.search(r'"book_id"\s*:\s*(\d+)', resp.text or "")
                if mm:
                    bid = mm.group(1)
                    code, kind = verify(bid)
                    ok = code == 200 and kind == "pdf"
                    rec.update(status="ok" if ok else "verify_pending", book=bid,
                               download_status=code, served=kind,
                               sha256=hashlib.sha256(up.read_bytes()).hexdigest())
                    log(f"{'OK' if ok else 'VERIFY'} {n}/{len(ready)} /book/{bid} dl={code} {kind} {title[:70]}")
                    if ok:
                        for p in {src, up, dst}:
                            try:
                                p.unlink(missing_ok=True)
                            except OSError:
                                pass
                else:
                    st2, h2 = check(s, title)
                    if st2 == 200 and h2:
                        rec.update(status="exists", book=str(h2[0].get("book_id")))
                        log(f"POST-EXISTS /book/{h2[0].get('book_id')} {title[:70]}")
                    else:
                        rec.update(status="NOT-SAVED", code=resp.status_code,
                                   body=(resp.text or "")[:200])
                        log(f"NOT-SAVED {resp.status_code} {title[:70]}")
        except Exception as exc:
            rec.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            log(f"FAIL {title[:70]} {rec['error'][:90]}")
        prior[issue] = rec
        RESULT.write_text(json.dumps(list(prior.values()), ensure_ascii=False, indent=1),
                          encoding="utf-8")
        n_done += 1
        if limit and n_done >= limit:
            log(f"limit reached ({limit})")
            break
        time.sleep(1.0)
    log("done " + str(Counter(r.get("status") for r in prior.values())))


if __name__ == "__main__":
    main()
