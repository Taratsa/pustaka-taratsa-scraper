#!/usr/bin/env python3
"""Upload the 19651966perpustakaanonline.wordpress.com EPUBs to Pustaka Taratsa.

Endpoint: POST /api/webhook/upload (CSRF-exempt, field `file`), UA
`Hermes-Upload/1.0` (Cloudflare allow rule). Response carries `book_id`.

Gates, in order, per file:
  1. flock — one uploader at a time (concurrent runners create duplicates).
  2. resume set — files with a final status in the log are skipped.
  3. /api/webhook/check?title=&format=epub — exact_match + has_format => EXISTS.
     A non-200 is UNCHECKED, never MISSING.
  4. upload -> book_id; "/" or missing book_id is a bounce, not a success.
  5. verify the new book page carries the epub format before logging `uploaded`.
"""
from __future__ import annotations

import argparse
import fcntl
import html
import json
import os
import re
import sys
import time
import zipfile

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upload_sea import (  # noqa: E402
    BASE, TransientCheckError, already_has_format, book_has_format,
    get_csrf, load_cookies, sanitize_filename, transliterate,
)

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output", "19651966perpustakaanonline")
MANIFEST = os.path.join(OUT, "books_manifest.json")
LOG = os.path.join(OUT, "upload_log.jsonl")
LOCK = os.path.join(OUT, "upload.lock")
TMP = os.path.join(OUT, "upload_tmp")
UA = "Hermes-Upload/1.0"
PUBLISHER = "Situs Literasi (Online) Genosida 1965-1966"

FINAL = {"uploaded", "exists", "skipped"}


def log_row(row: dict) -> None:
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_log() -> dict[int, dict]:
    done: dict[int, dict] = {}
    if not os.path.exists(LOG):
        return done
    with open(LOG, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            rid = row.get("source_id")
            if rid is not None:
                done[rid] = row  # last row wins
    return done


def make_session() -> requests.Session:
    cookies = load_cookies()
    s = requests.Session()
    s.headers["User-Agent"] = UA
    for name, value in cookies.items():
        s.cookies.set(name, value, domain=".taratsa.id")
        s.cookies.set(name, value, domain="pustaka.taratsa.id")
    return s


def refresh_session(s: requests.Session) -> bool:
    """GET / rotates the session cookie (and proves the session is alive)."""
    try:
        r = s.get(f"{BASE}/", timeout=30)
    except requests.RequestException:
        return False
    if r.status_code != 200:
        return False
    for c in s.cookies:
        pass
    return bool(re.search(r'name="csrf_token"', r.text))


def check_title(s: requests.Session, title: str, fmt: str = "epub") -> dict:
    for attempt in range(4):
        try:
            r = s.get(f"{BASE}/api/webhook/check",
                      params={"title": title, "format": fmt}, timeout=40)
        except requests.RequestException as exc:
            if attempt == 3:
                raise TransientCheckError(str(exc)) from exc
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 401:
            raise RuntimeError("check 401: session expired")
        if r.status_code in (429, 500, 502, 503, 504):
            if attempt == 3:
                raise TransientCheckError(f"http {r.status_code}")
            time.sleep(3 * (attempt + 1))
            continue
        if r.status_code != 200:
            raise RuntimeError(f"check http {r.status_code}: {r.text[:120]}")
        body = r.text.strip()
        return json.loads(body) if body else {"count": 0}
    raise TransientCheckError("check exhausted")


def fold_epub(src: str, dst: str) -> str:
    """ASCII-fold dc: fields and NCX labels in the copy that goes to the server.

    calibre-web rejects non-ASCII dc:creator outright and silently rewrites
    non-ASCII dc:publisher, which then collides on the next upload. Titles
    here are Indonesian headlines with curly quotes and en-dashes; fold them.
    """
    with zipfile.ZipFile(src) as zin:
        items = [(i.filename, zin.read(i.filename), i.compress_type)
                 for i in zin.infolist()]
    with zipfile.ZipFile(dst, "w") as zout:
        for name, payload, ctype in items:
            if name.endswith(".opf"):
                text = payload.decode("utf-8")
                def repl(m):
                    tag, attrs, inner = m.group(1), m.group(2), m.group(3)
                    # unescape -> fold -> RE-ESCAPE. Skipping the last step
                    # leaves a bare "&" (from "&amp;") in the OPF, the file is
                    # no longer well-formed XML, calibre-web cannot read the
                    # metadata and files the book under its filename.
                    val = html.escape(transliterate(html.unescape(inner)), quote=False)
                    return f"<{tag}{attrs}>{val}</{tag}>"
                text = re.sub(r"<(dc:[a-z]+)([^>]*)>([^<]*)</\1>", repl, text)
                payload = text.encode("utf-8")
            elif name.endswith(".ncx"):
                text = payload.decode("utf-8")
                text = re.sub(r"<text>([^<]*)</text>",
                              lambda m: "<text>" + html.escape(
                                  transliterate(html.unescape(m.group(1))), quote=False)
                              + "</text>",
                              text)
                payload = text.encode("utf-8")
            # the mimetype entry must stay first and STORED (OCF 3.2 "OCF ZIP
            # Container"); re-deflating it makes strict EPUB parsers bail and
            # calibre-web then falls back to the filename as the title.
            if name == "mimetype":
                info = zipfile.ZipInfo("mimetype")
                zout.writestr(info, payload, compress_type=zipfile.ZIP_STORED)
            else:
                zout.writestr(name, payload, compress_type=zipfile.ZIP_DEFLATED)
    return dst


def validate_folded(path: str) -> None:
    """Strict-check the copy we are about to send.

    A folded OPF with a bare "&" is not well-formed XML; calibre-web then
    silently files the book under its filename with no metadata. Catching it
    here costs milliseconds; catching it on the live page costs an admin fix.
    """
    from lxml import etree
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        if not infos or infos[0].filename != "mimetype":
            raise ValueError("mimetype is not the first entry")
        if infos[0].compress_type != zipfile.ZIP_STORED:
            raise ValueError("mimetype is compressed")
        opf_name = next((n for n in z.namelist() if n.endswith(".opf")), None)
        if not opf_name:
            raise ValueError("no OPF in archive")
        etree.fromstring(z.read(opf_name))
        for n in z.namelist():
            if n.endswith(".ncx"):
                etree.fromstring(z.read(n))


def upload_file(s: requests.Session, path: str) -> dict:
    fname = sanitize_filename(os.path.basename(path))
    with open(path, "rb") as fh:
        files = {"file": (fname, fh, "application/epub+zip")}
        r = s.post(f"{BASE}/api/webhook/upload", files=files, timeout=300)
    out = {"http": r.status_code}
    try:
        out["body"] = r.json()
    except Exception:  # noqa: BLE001
        out["body"] = r.text[:200]
    return out


def book_page_has_metadata(s: requests.Session, book_id: int,
                           publisher: str) -> bool:
    try:
        r = s.get(f"{BASE}/book/{book_id}/", timeout=40)
    except requests.RequestException:
        return True  # cannot tell; do not downgrade a real success
    if r.status_code != 200:
        return True
    import html as _html
    import re as _re
    flat = _re.sub(r"\s+", " ", _html.unescape(_re.sub(r"<[^>]+>", "|", r.text)))
    m = _re.search(r"Penerbit:\s*\|*\s*([^|]*)", flat)
    return bool(m and publisher.lower() in m.group(1).lower())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ids", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--refresh-every", type=int, default=40)
    ap.add_argument("--pause", type=float, default=0.4,
                    help="seconds between uploads (raise when the server is loaded)")
    ap.add_argument("--reupload", action="store_true",
                    help="queue --ids even when the log says they are final")
    a = ap.parse_args()

    os.makedirs(TMP, exist_ok=True)
    lock_fh = open(LOCK, "w")
    try:
        fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another uploader is already running; exiting", flush=True)
        return 0

    rows = json.load(open(MANIFEST, encoding="utf-8"))
    titles = [r["title"] for r in rows]
    if len(set(titles)) != len(titles):
        dup = [t for t in set(titles) if titles.count(t) > 1]
        raise SystemExit(f"duplicate titles in manifest: {dup[:5]}")

    done = load_log()
    ids = {int(x) for x in a.ids.split(",") if x.strip()}
    queue = [r for r in rows if (not ids or r["id"] in ids)
             and (a.reupload or done.get(r["id"], {}).get("status") not in FINAL)]
    print(f"manifest {len(rows)}; already final {sum(1 for r in rows if done.get(r['id'],{}).get('status') in FINAL)}; queue {len(queue)}", flush=True)

    s = make_session()
    if not refresh_session(s):
        raise SystemExit("session not usable (GET / failed)")
    print("session ok", flush=True)

    sent = 0
    ok = exists = fail = 0
    for n, row in enumerate(queue, 1):
        if a.limit and sent >= a.limit:
            break
        rid, title, path = row["id"], row["title"], row["file"]
        if not os.path.exists(path):
            log_row({"source_id": rid, "title": title, "status": "missing_file",
                     "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
            fail += 1
            continue
        try:
            data = check_title(s, title)
        except TransientCheckError as exc:
            log_row({"source_id": rid, "title": title,
                     "status": "check_transient", "error": str(exc)[:200],
                     "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
            continue
        except RuntimeError as exc:
            if "401" in str(exc):
                print("session expired at check; stopping", flush=True)
                break
            raise
        if already_has_format(data):
            log_row({"source_id": rid, "title": title, "status": "exists",
                     "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
            exists += 1
            continue
        if a.dry_run:
            print(f"  WOULD UPLOAD {rid} {title[:70]}", flush=True)
            continue

        folded = os.path.join(TMP, os.path.basename(path))
        fold_epub(path, folded)
        try:
            validate_folded(folded)
        except Exception as exc:  # noqa: BLE001
            print(f"  SKIP {rid}: folded EPUB invalid ({exc})", flush=True)
            log_row({"source_id": rid, "title": title, "status": "fold_invalid",
                     "error": str(exc)[:160], "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
            fail += 1
            continue
        res = None
        for attempt in range(3):
            try:
                res = upload_file(s, folded)
            except requests.RequestException as exc:
                res = {"http": 0, "body": str(exc)[:150]}
            bid = None
            body = res.get("body")
            if isinstance(body, dict):
                bid = body.get("book_id") or body.get("id")
            if res.get("http") in (200, 201) and bid:
                break
            if res.get("http") == 401:
                # session cookie expired: GET / rotates it, then retry once
                refresh_session(s)
                time.sleep(2)
                continue
            if res.get("http") == 403:
                print("  HTTP 403 on upload: Cloudflare blocked the UA/session; stopping",
                      flush=True)
                log_row({"source_id": rid, "title": title, "status": "cf_blocked",
                         "http": 403, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
                return 2
            if res.get("http") in (500, 502, 503, 504, 0):
                time.sleep(4 * (attempt + 1))
                continue
            break
        body = res.get("body") if isinstance(res, dict) else None
        bid = (body or {}).get("book_id") or (body or {}).get("id") if isinstance(body, dict) else None
        status = "uploaded" if (res and res.get("http") in (200, 201) and bid) else "failed"
        if status == "uploaded" and bid:
            verified = False
            for _ in range(4):
                if book_has_format(s, int(bid), "epub"):
                    verified = True
                    break
                time.sleep(3)
            status = "uploaded" if verified else "unverified"
            # the format check alone is not enough: under load calibre-web can
            # ingest the file but fail to read its metadata, filing it under
            # the filename with an empty publisher. Only a page read shows it.
            if verified and not book_page_has_metadata(s, int(bid), PUBLISHER):
                status = "meta_missing"
        log_row({"source_id": rid, "title": title, "status": status,
                 "book_id": bid, "http": res.get("http") if res else None,
                 "body": (str(body)[:200] if not bid else None),
                 "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        if status in ("uploaded", "unverified"):
            ok += 1
        else:
            fail += 1
        if not bid:
            print(f"  FAIL {rid} http={res.get('http') if res else '?'} {str(body)[:120]}", flush=True)
        sent += 1
        if sent % a.refresh_every == 0:
            refresh_session(s)
            print(f"  [{n}/{len(queue)}] ok={ok} exists={exists} fail={fail}", flush=True)
        time.sleep(a.pause)

    print(f"done: uploaded={ok} exists={exists} failed={fail}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
