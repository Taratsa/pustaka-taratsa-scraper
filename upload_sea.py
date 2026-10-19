#!/usr/bin/env python3
"""Upload SEA Anarchist Library EPUBs to old-pustaka.taratsa.id.

Reads books.json from the scraper output for title/author metadata, then
per file: format-aware check -> upload -> verify. Resumable: every decision
is appended to a JSONL log, and already-logged slugs are skipped on re-run.

Design notes
------------
- Cookies are set on BOTH ``.taratsa.id`` and ``pustaka.taratsa.id`` because
  Cloudflare routes old-pustaka -> pustaka session storage while ``requests``
  does strict domain matching (skill: "Cookie Domain Quirk").
- CSRF is refreshed every ``--csrf-every`` uploads; the token is single-use
  per form render, and a stale one silently 401s.
- Skip only on ``exact_match AND has_format``. ``exact_match`` without the
  format means the book exists in another format and we still upload ours.
- A ``{"location": "/"}`` response with HTTP 200 is a failure, not a success:
  calibre-web bounced the file. Always verify via the check API afterwards.
"""
from __future__ import annotations

import argparse
import html
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import time
import unicodedata
import zipfile
from typing import Any, Dict, List, Optional

import requests

LOG = logging.getLogger("upload_sea")

BASE = "https://old-pustaka.taratsa.id"
SKILL_DIR = os.path.expanduser(
    "~/.hermes/skills/productivity/pustaka-taratsa-upload"
)
COOKIE_FILE = os.path.join(SKILL_DIR, "cookies.env")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36"

# Filename chars that break multipart parsing on this network path (skill:
# "Filename special chars cause HTTP 000"). Sanitize to ASCII-safe.
_UNSAFE = re.compile(r"[^\w.\-]+", re.UNICODE)

# Strip any markup that leaked inside a dc: element before folding it.
_CLEAN = re.compile(r"<[^>]+>")

# Typographic characters that survive NFKD but are still non-ASCII.
_PUNCT_MAP = {
    ord("‘"): "'", ord("’"): "'", ord("‚"): "'",
    ord("“"): '"', ord("”"): '"', ord("„"): '"',
    ord("–"): "-", ord("—"): "-", ord("―"): "-",
    ord("…"): "...",
    ord(" "): " ",
}


def sanitize_filename(name: str) -> str:
    name = name.replace("–", "-").replace("—", "-")
    name = _UNSAFE.sub("_", name)
    return name.strip("._") or "book.epub"


def transliterate(text: str) -> str:
    """Fold accented Latin characters to ASCII (Öcalan -> Ocalan).

    calibre-web on this instance rejects any upload whose ``dc:creator``
    contains a non-ASCII character with HTTP 200 + ``{"location": "/"}``
    and no error — verified 2026-10-18 against a nonsense name that cannot
    exist in the database, so it is a server-side author-handling bug, not
    a collision. Title/publisher/description accept non-ASCII fine, so only
    the creator is folded.
    """
    decomposed = unicodedata.normalize("NFKD", text)
    folded = "".join(c for c in decomposed if not unicodedata.combining(c))
    # NFKD leaves typographic punctuation alone; fold the common ones so
    # the result is pure ASCII (verified needed: U+2013 en-dash and U+2019
    # right single quote both survive NFKD and still bounce the upload).
    return folded.translate(_PUNCT_MAP)


def _fold_metadata_fields(text: str) -> str:
    """Fold the text of every dc: field in an OPF or NCX to ASCII.

    The lookahead keeps the content group from swallowing the closing tag's
    "</" — without it the non-greedy `.*?` runs into `</`, the closing tag
    then fails to match, and the tag is deleted outright, leaving the OPF
    unparseable.
    """
    return re.sub(
        r"(<(\w+:)?(creator|title|publisher|subject|description|source|date|language|identifier)\b[^>]*>)"
        r"(.*?)(?=<)(</(\w+:)?\3>)",
        lambda m: m.group(1) + transliterate(m.group(4)) + m.group(5),
        text,
        flags=re.DOTALL,
    )


def _fold_ncx_labels(text: str) -> str:
    """Fold NCX ``<text>`` labels (title + author) to ASCII."""
    return re.sub(
        r"(<text>)(.*?)(?=<)(</text>)",
        lambda m: m.group(1) + transliterate(m.group(2)) + m.group(3),
        text,
        flags=re.DOTALL,
    )


def prepare_epub(src: str, dst: str) -> str:
    """Copy ``src`` to ``dst`` with navigation metadata folded to ASCII.

    The on-disk source keeps its correct diacritics; only the copy sent to
    the server is folded.

    Why every field, not just the creator
    -------------------------------------
    The server silently normalises an accented ``dc:publisher`` on the way
    in and stores the ASCII form, so re-uploading the same accented value
    later is treated as a duplicate publisher and the upload is bounced
    with ``http=200 loc='/'`` and no error. Verified 2026-10-18 against
    ``Lêgerîn Indonesia``: it landed once as "Legerin Indonesia" (book
    7499) and every subsequent upload of the accented spelling failed,
    while the same accented string inside ``dc:description`` uploaded fine
    and single-accent publishers with no existing record uploaded fine.
    Folding every dc: field up front keeps the sent value and the stored
    value identical, so the collision cannot form.
    """
    with zipfile.ZipFile(src) as zin:
        items = [(i.filename, zin.read(i.filename)) for i in zin.infolist()]

    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, payload in items:
            if name.endswith(".opf"):
                payload = _fold_metadata_fields(payload.decode("utf-8", "replace")).encode("utf-8")
            elif name.endswith(".ncx"):
                payload = _fold_ncx_labels(payload.decode("utf-8", "replace")).encode("utf-8")
            zout.writestr(name, payload)
    return dst


def load_cookies() -> Dict[str, str]:
    out: Dict[str, str] = {}
    with open(COOKIE_FILE, "rb") as f:
        for line in f.read().decode("utf-8", "replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out.setdefault(k.strip(), v.strip())
    missing = [k for k in ("cf_clearance", "session", "remember_token") if not out.get(k)]
    if missing:
        raise SystemExit(f"missing cookies in {COOKIE_FILE}: {missing}")
    return out


def make_session(cookies: Dict[str, str]) -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = UA
    for name, value in cookies.items():
        s.cookies.set(name, value, domain=".taratsa.id")
        s.cookies.set(name, value, domain="pustaka.taratsa.id")
    return s


def get_csrf(s: requests.Session) -> str:
    r = s.get(f"{BASE}/", timeout=30)
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', r.text)
    if not m:
        raise RuntimeError(
            f"no CSRF on / (http={r.status_code}, title guess={r.text[:80]!r})"
        )
    return m.group(1)


class TransientCheckError(RuntimeError):
    """The check endpoint failed in a way that may succeed on a retry.

    A 502/503/504 here is the reverse proxy or the app being briefly down,
    not a statement about the book. Treating it as a hard failure marks the
    slug ``rejected``, and a plain re-run then skips it forever — so a
    minute of server flakiness can silently drop books from the corpus.
    Raised instead so the caller can retry and, failing that, record it as
    ``check_transient`` (retryable) rather than ``rejected`` (permanent).
    """


_FMT_URL_RE = re.compile(r"/read/(\d+)/([a-z0-9]+)")


def book_has_format(
    s: requests.Session, book_id: int, fmt: str = "epub"
) -> bool:
    """Ask the book page whether *this record* carries ``fmt``.

    Ground truth. The check API cannot be trusted for this in either
    direction, verified 2026-10-19:

    * ``results[]`` is a fuzzy top-10, so it reports ``exact_match=False``
      for the very books we just uploaded, and both our pre-fix and
      post-fix verifiers called those uploads UNVERIFIED — which is what
      caused a second copy of 38 masasilam books.
    * top-level ``exact_match=True`` for "Madilog" resolves to a *different*
      book that already carried the format, so trusting it would have
      skipped a genuine upload.

    The page under ``/book/<id>/`` lists real formats, and the id is unique.
    """
    try:
        r = s.get(f"{BASE}/book/{book_id}/", timeout=30)
    except requests.RequestException as exc:
        LOG.warning("book page %s failed: %s", book_id, exc)
        return False
    if r.status_code != 200:
        return False
    return any(
        bid == str(book_id) and ext.lower() == fmt.lower()
        for bid, ext in _FMT_URL_RE.findall(r.text)
    )


def check(s: requests.Session, title: str, fmt: str = "epub") -> Dict[str, Any]:
    """Format-aware dedupe check. Raises on auth failure.

    ``fmt`` is the format we are about to upload, so ``has_format`` in the
    response means "this exact title already carries *this* format". A book
    that exists as EPUB is not a reason to skip a PDF upload and vice versa.

    NOTE: ``author`` is deliberately NOT sent. This instance's
    /api/webhook/check 500s on any non-empty ``author`` value (verified
    2026-10-18: ASCII, non-ASCII and empty-string-vs-omitted all
    reproduce it) — a server-side bug, not a client issue. Title-only
    is still accurate because we only skip on ``exact_match AND
    has_format``; the server dedupes by exact title+author at upload time.
    """
    params = {"title": title, "format": fmt}
    last_exc: Optional[Exception] = None
    for attempt in range(3):
        try:
            r = s.get(f"{BASE}/api/webhook/check", params=params, timeout=30)
        except requests.RequestException as exc:
            last_exc = exc
            if attempt == 2:
                raise TransientCheckError(f"check request failed: {exc}") from exc
            time.sleep(1.5 * (attempt + 1))
            continue
        if r.status_code in (502, 503, 504):
            last_exc = RuntimeError(f"check http={r.status_code}")
            if attempt == 2:
                raise TransientCheckError(str(last_exc)) from last_exc
            time.sleep(1.5 * (attempt + 1))
            continue
        if r.status_code != 200:
            raise RuntimeError(f"check http={r.status_code}: {r.text[:120]}")
        body = r.text.strip()
        if not body:
            return {"count": 0}
        data = json.loads(body)
        if "error" in data:
            raise RuntimeError(f"check error: {data['error']}")
        return data
    raise TransientCheckError(f"check exhausted retries: {last_exc}")


def already_has_format(data: Dict[str, Any]) -> bool:
    """True only when the exact title already carries an EPUB."""
    for res in data.get("results") or []:
        if res.get("exact_match") and res.get("has_format"):
            return True
    return False


# calibre-web picks the format from the uploaded filename, so the extension
# is what matters; the MIME type is only a hint.
_MIME = {
    ".epub": "application/epub+zip",
    ".pdf": "application/pdf",
}


def upload(
    s: requests.Session, path: str, csrf: str, title: str, timeout: int = 180
) -> Dict[str, Any]:
    fname = sanitize_filename(os.path.basename(path))
    mime = _MIME.get(os.path.splitext(fname)[1].lower(), "application/octet-stream")
    with open(path, "rb") as fh:
        files = {
            "csrf_token": (None, csrf),
            "btn-upload": (fname, fh, mime),
        }
        r = s.post(f"{BASE}/upload", files=files, timeout=timeout)
    out: Dict[str, Any] = {"http": r.status_code}
    try:
        out["body"] = r.json()
    except Exception:
        out["body"] = r.text[:160]
    return out


def upload_location(out: Dict[str, Any]) -> str:
    """Return the post-upload redirect path, or "" when the upload failed.

    calibre-web answers a *successful* upload with HTTP 200 and
    ``{"location": "/book/<id>/"}``. A bounced upload answers HTTP 200 with
    ``{"location": "/"}`` and no error. Callers that only check the status
    code treat both as success — that is what let 29 duplicate records
    accumulate during the 2026-10-18 metadata bisect, because every test
    upload returned 200 and was recorded as done. Always route through
    this helper and treat "/" as failure.
    """
    body = out.get("body")
    if out.get("http") != 200 or not isinstance(body, dict):
        return ""
    loc = (body.get("location") or "").strip()
    return "" if loc.strip("/") == "" else loc


_BOOK_ID_RE = re.compile(r"/book/(\d+)")


def upload_book_id(location: str) -> Optional[int]:
    """Parse the new record's id out of ``/book/<id>/``, or None."""
    m = _BOOK_ID_RE.search(location or "")
    return int(m.group(1)) if m else None


def verify(
    s: requests.Session,
    title: str,
    author: str = "",
    fmt: str = "epub",
    book_id: Optional[int] = None,
) -> bool:
    """Confirm the book we just created carries ``fmt``.

    Prefer ``book_id``: the upload response hands back the new record's id,
    and a bare id match cannot false-positive. Title matching is a fallback
    only, and it is unreliable in both directions — short titles like "Abu"
    match as substrings of unrelated books and never come back exact, while
    a shared title like "Madilog" returns exact_match for a *different*
    book that already carried the format.

    ``fmt`` must match what was just uploaded, or PDF uploads get verified
    against EPUB and reported UNVERIFIED while the file actually landed.
    """
    if book_id is not None:
        # Ground truth: the record we just created, read from its own page.
        return book_has_format(s, book_id, fmt)
    try:
        data = check(s, title, fmt)
    except Exception as exc:
        LOG.warning("verify failed for %r: %s", title, exc)
        return False
    return already_has_format(data)


def load_catalog(path: str) -> List[Dict[str, Any]]:
    """Load a book catalog as a list of {key,title,author,file_path} rows.

    Two shapes are accepted, because the scrapers emit both:

    * ``books_manifest.json`` — rows carry ``file_path`` directly. Preferred,
      because the on-disk name need not match the slug (masasilam writes
      ``{id}-{slug}.epub``, and kabe mixes bare slugs with id-prefixed ones).
    * ``books.json`` — rows carry ``slug`` but no ``file_path``; the caller
      resolves the file from ``--files-dir`` by slug instead.

    Rows with neither ``file_path`` nor ``slug`` are dropped: a manifest
    reports undownloaded books with ``file_path: None``, and uploading those
    would only produce per-file noise.
    """
    data = json.load(open(path))
    rows = data["books"] if isinstance(data, dict) and "books" in data else data
    out: List[Dict[str, Any]] = []
    for b in rows:
        fp = b.get("file_path")
        slug = str(b.get("slug") or "").strip()
        key = str(b.get("key") or (fp or slug or "")).strip()
        if fp:
            key = os.path.basename(str(fp))
        elif not slug:
            continue
        out.append(
            {
                "key": key,
                "title": str(b.get("title") or "").strip(),
                "author": str(b.get("author") or b.get("authorNames") or "").strip(),
                "file_path": str(fp) if fp else None,
                "slug": slug,
            }
        )
    return out


def load_manifest(path: str) -> Dict[str, Dict[str, Any]]:
    done: Dict[str, Dict[str, Any]] = {}
    if not os.path.exists(path):
        return done
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("slug"):
                # A transient failure must not mask an earlier success: if a
                # slug was uploaded and a later flaky run logged
                # ``check_transient``, keep the successful record.
                prev = done.get(rec["slug"])
                if prev and prev.get("status") == "uploaded" and rec.get(
                    "status"
                ) in ("check_transient", "check_failed", "rejected"):
                    continue
                done[rec["slug"]] = rec
    return done


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--books-json",
        default="output/sea-anarchist-library/books.json",
    )
    ap.add_argument(
        "--files-dir", default="output/sea-anarchist-library/files"
    )
    ap.add_argument(
        "--log", default="output/sea-anarchist-library/upload_log.jsonl"
    )
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--csrf-every", type=int, default=15)
    ap.add_argument("--sleep-s", type=float, default=0.8)
    ap.add_argument("--max-mb", type=float, default=100.0,
                    help="skip files larger than this (Cloudflare ~100MB ceiling)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", nargs="*", default=None, help="slug substrings")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )

    books = load_catalog(args.books_json)
    # Keyed by the on-disk name when the catalog carries file_path, else by
    # slug, so a manifest-driven run matches what --files-dir actually holds.
    by_key = {b["key"]: b for b in books}

    logged = load_manifest(args.log)
    LOG.info(
        "%d books in catalog, %d already logged", len(books), len(logged)
    )

    cookies = load_cookies()
    s = make_session(cookies)
    csrf = get_csrf(s)
    LOG.info("csrf ok (%d chars)", len(csrf))

    pending = []
    oversize = []  # (key, path, book, size) skipped by --max-mb
    no_meta = 0
    for name in sorted(os.listdir(args.files_dir)):
        stem, ext = os.path.splitext(name)
        if ext.lower() not in (".epub", ".pdf"):
            continue
        book = by_key.get(name)
        if book is None:
            # Slug-keyed catalogs name files "{slug}.epub"; manifest catalogs
            # name them "{id}-{slug}.epub", so try the bare stem too.
            book = by_key.get(stem)
        if book is None:
            no_meta += 1
            continue
        # Prefer the catalog's own path: it is authoritative when present and
        # keeps the run honest if --files-dir was passed as a relative path.
        path = book["file_path"] or os.path.join(args.files_dir, name)
        if not os.path.exists(path):
            path = os.path.join(args.files_dir, name)
        if not os.path.exists(path):
            LOG.warning("missing file for %s: %s", book["key"], path)
            continue
        if args.only and not any(o in name for o in args.only):
            continue
        prev = logged.get(book["key"])
        if prev and prev.get("status") in ("uploaded", "exists"):
            continue
        # Cloudflare kills uploads over ~100MB before Calibre-Web finishes
        # (real ceiling confirmed 2026-08-14; >180MB is a guaranteed 524).
        # Record as size_blocked - retryable, not rejected - so a later
        # compression pass (or server-side copy) can clear it on re-run.
        max_bytes = args.max_mb * 1000 * 1000
        fsize = os.path.getsize(path)
        if fsize > max_bytes:
            LOG.warning(
                "size_blocked %s (%.1fMB > %.0fMB)",
                name,
                fsize / (1000 * 1000),
                args.max_mb,
            )
            oversize.append((book["key"], path, book, fsize))
            continue
        pending.append((book["key"], path, book, ext.lstrip(".").lower(), prev))

    if args.limit:
        pending = pending[: args.limit]
    if no_meta:
        LOG.warning(
            "%d .epub file(s) in %s had no catalog entry; skipped",
            no_meta,
            args.files_dir,
        )
    LOG.info("%d pending uploads", len(pending))

    ok = skipped = failed = 0
    csrf_used = 0

    with open(args.log, "a") as logf:

        def record(slug: str, status: str, **extra: Any) -> None:
            logf.write(
                json.dumps(
                    {"slug": slug, "status": status, "ts": time.time(), **extra},
                    ensure_ascii=False,
                )
                + "\n"
            )
            logf.flush()

        # size_blocked is retryable, not terminal: a compression pass or a
        # --max-mb bump clears it on the next run. Recorded here (not in the
        # scan loop) because record() only exists once the log is open.
        for okey, _opath, obook, osize in oversize:
            record(okey, "size_blocked", title=obook["title"], size=osize)

        for i, (slug, path, book, fmt, prev) in enumerate(pending, 1):
            title = (book.get("title") or "").strip()
            author = (book.get("author") or "").strip()

            try:
                data_chk = check(s, title, fmt)
            except TransientCheckError as exc:
                # Retryable: a flaky check must not be recorded as
                # ``rejected``, or the next run skips the slug forever.
                LOG.error("[%d/%d] check transient %s: %s", i, len(pending), slug, exc)
                record(slug, "check_transient", error=str(exc))
                failed += 1
                continue
            except RuntimeError as exc:
                LOG.error("[%d/%d] check failed %s: %s", i, len(pending), slug, exc)
                record(slug, "check_failed", error=str(exc))
                failed += 1
                continue

            # Pre-upload dedupe: if the record we logged for this slug on an
            # earlier pass still carries this format, it is already there.
            # Reading the *page* rather than trusting the log is what stops a
            # stale "unverified" entry from producing a second copy — the
            # failure that duplicated 38 masasilam books on 2026-10-19.
            prev_bid = upload_book_id(str((prev or {}).get("location") or ""))
            if prev_bid is not None and book_has_format(s, prev_bid, fmt):
                LOG.info("[%d/%d] EXISTS  %s -> /book/%d/", i, len(pending), title[:60], prev_bid)
                record(slug, "exists", title=title, location=f"/book/{prev_bid}/")
                skipped += 1
                continue

            if already_has_format(data_chk):
                LOG.info("[%d/%d] EXISTS  %s", i, len(pending), title[:60])
                record(slug, "exists", title=title)
                skipped += 1
                continue

            if args.dry_run:
                LOG.info("[%d/%d] WOULD UPLOAD  %s", i, len(pending), title[:60])
                continue

            if csrf_used >= args.csrf_every:
                try:
                    csrf = get_csrf(s)
                    csrf_used = 0
                except Exception as exc:
                    LOG.error("csrf refresh failed: %s", exc)
                    record(slug, "csrf_failed", error=str(exc))
                    failed += 1
                    continue

            # Server-side bug: any non-ASCII in the OPF creator bounces the
            # upload (HTTP 200 + location "/"). Fold a temp copy to ASCII;
            # the on-disk source keeps its diacritics.
            #
            # Scan the *file*, not just the scraped author: the NCX nav
            # carries the author too, and it can hold non-ASCII the listing
            # summary does not. Failing to fold the NCX bounces the upload
            # even when the OPF creator is clean.
            upload_path = path
            tmp_path = None
            # PDFs cannot be folded this way: their metadata lives in
            # compressed streams, so rewriting bytes here would corrupt the
            # file. Their scrapers embed metadata before download instead.
            needs_fold = fmt == "epub" and bool(
                author and author != transliterate(author)
            )
            if fmt == "epub" and not needs_fold:
                try:
                    with zipfile.ZipFile(path) as zf:
                        needs_fold = any(
                            zf.read(n).decode("utf-8", "ignore") != zf.read(n).decode("ascii", "ignore")
                            for n in zf.namelist()
                            if n.endswith((".opf", ".ncx"))
                        )
                except (zipfile.BadZipFile, OSError) as exc:
                    LOG.warning("unreadable epub %s: %s", slug, exc)

            if needs_fold:
                fd, tmp_path = tempfile.mkstemp(suffix=".epub", dir=tempfile.gettempdir())
                os.close(fd)
                upload_path = prepare_epub(path, tmp_path)
                LOG.debug("folded nav metadata for %s", slug)

            try:
                res = upload(s, upload_path, csrf, title)
            finally:
                if tmp_path and os.path.exists(tmp_path):
                    os.unlink(tmp_path)
            csrf_used += 1
            # upload_location() collapses HTTP 200 + {"location": "/"} to
            # "" — a bounced upload, not a success. Checking only the status
            # code is what created 29 duplicate records on 2026-10-18.
            loc = upload_location(res)

            if loc:
                time.sleep(args.sleep_s)
                if verify(s, title, author, fmt, upload_book_id(loc)):
                    LOG.info("[%d/%d] UPLOADED %s -> %s", i, len(pending), title[:55], loc)
                    record(slug, "uploaded", title=title, location=loc)
                    ok += 1
                else:
                    LOG.warning(
                        "[%d/%d] UNVERIFIED %s (loc=%s) — retry pass needed",
                        i, len(pending), title[:55], loc,
                    )
                    record(slug, "unverified", title=title, location=loc)
                    failed += 1
            else:
                LOG.error(
                    "[%d/%d] REJECTED %s http=%d loc=%r body=%r",
                    i, len(pending), title[:55], res["http"], loc, str(res.get("body"))[:120],
                )
                record(slug, "rejected", title=title, http=res["http"], body=str(res.get("body"))[:300])
                failed += 1

            time.sleep(args.sleep_s)

    LOG.info("done: uploaded=%d exists=%d failed=%d", ok, skipped, failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
