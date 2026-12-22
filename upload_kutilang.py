#!/usr/bin/env python3
"""Upload prepared Kutilang/Suropati/Waspada PDFs to Pustaka Taratsa.

Per-file: exact title+pdf dedupe via /api/webhook/check, POST /api/webhook/upload,
verify /read/<id>/pdf == 200. Resumable: ledger skips uploaded/exists rows.
Usage: upload_kutilang.py [--limit N] [--sleep S]
"""
import argparse, fcntl, json, time
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parent
BASE_DIR = ROOT / "output/majalah_kutilang_gdrive"
MANIFEST = BASE_DIR / "prepare_manifest.jsonl"
LEDGER = BASE_DIR / "upload_ledger.jsonl"
LOCK = BASE_DIR / "upload.lock"
BASE = "https://pustaka.taratsa.id"
UA = "Hermes-Upload/1.0"
COOKIES = Path.home() / ".hermes/skills/productivity/pustaka-taratsa-upload/cookies.env"


def load_cookies():
    out = {}
    for line in COOKIES.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def make_session():
    s = requests.Session()
    s.headers["User-Agent"] = UA
    for k, v in load_cookies().items():
        s.cookies.set(k, v, domain=".taratsa.id")
        s.cookies.set(k, v, domain="pustaka.taratsa.id")
    return s


def exact_pdf(result):
    for it in result.get("results") or []:
        fmts = {str(x).lower() for x in (it.get("formats") or [])}
        if it.get("exact_match") and (it.get("has_format") is True or "pdf" in fmts):
            return it
    return None


def check(s, title):
    for attempt in range(4):
        r = s.get(BASE + "/api/webhook/check", params={"title": title, "format": "pdf"}, timeout=60)
        if r.status_code == 200:
            return r.json()
        time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"check HTTP {r.status_code}")


def load_ledger():
    done = {}
    if LEDGER.exists():
        for line in LEDGER.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                done[row["title"]] = row
    return done


def append(row):
    with open(LEDGER, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=3.0)
    args = ap.parse_args()

    lock = open(LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another upload_kutilang run holds the lock; exiting")
        return 2

    rows = [json.loads(l) for l in MANIFEST.read_text().splitlines() if l.strip()]
    done = load_ledger()
    todo = [r for r in rows if done.get(r["title"], {}).get("status") not in ("uploaded", "exists")]
    if args.limit:
        todo = todo[: args.limit]
    print(f"manifest {len(rows)}, to process {len(todo)}")

    s = make_session()
    for i, r in enumerate(todo, 1):
        title = r["title"]
        path = Path(r["prepared_path"])
        rec = {"title": title, "file": path.name, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
        try:
            existing = exact_pdf(check(s, title))
            if existing:
                rec.update(status="exists", book_id=existing.get("book_id"), url=existing.get("url"))
                append(rec); print(f"{i}/{len(todo)} EXISTS {title}"); continue
            with path.open("rb") as fh:
                resp = s.post(BASE + "/api/webhook/upload",
                              files={"file": (path.name, fh, "application/pdf")}, timeout=900)
            try:
                body = resp.json()
            except ValueError:
                body = {"text": resp.text[:300]}
            rec.update(http=resp.status_code, body=body)
            book_id = body.get("book_id") or body.get("id")
            if resp.status_code == 200 and book_id:
                v = s.get(f"{BASE}/read/{book_id}/pdf", timeout=120, stream=True)
                v.close()
                rec.update(status="uploaded", book_id=book_id, verify_http=v.status_code)
                if v.status_code != 200:
                    rec["status"] = "verify_failed"
            else:
                rec["status"] = "failed"
            append(rec)
            print(f"{i}/{len(todo)} {rec['status'].upper()} {title} http={resp.status_code} id={book_id}")
        except Exception as exc:
            rec.update(status="failed", error=str(exc)[:300])
            append(rec)
            print(f"{i}/{len(todo)} FAILED {title}: {exc}")
            if "401" in str(exc) or "403" in str(exc):
                print("auth/WAF failure - stopping batch")
                break
        time.sleep(args.sleep)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
