#!/usr/bin/env python3
"""Retry Pustaka Agraria Drive downloads that hit the 'Virus scan warning' interstitial.

Drive serves large files through an HTML form (action=drive.usercontent.google.com/download,
hidden inputs id/export/confirm/uuid). Submitting that form returns the PDF.
Only items whose manifest status is a non-PDF response are retried. Each result is
verified by the %PDF- header before writing, then metadata is embedded from books.json.
"""
import json, os, re, sys, time, urllib.parse, urllib.request
from http.cookiejar import CookieJar

WS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, WS)
from pustaka.pdf import embed_pdf_metadata  # noqa: E402
import scrape_pustaka_agraria_v2 as s  # noqa: E402

OUT = os.path.join(WS, "output", "pustaka_agraria_v2")
UA = "Mozilla/5.0"


def fetch_via_interstitial(fid: str) -> bytes:
    jar = CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    page = op.open(urllib.request.Request(
        f"https://drive.google.com/uc?export=download&id={fid}", headers={"User-Agent": UA}), timeout=120)
    html_body = page.read().decode("utf-8", "replace")
    action = re.search(r'<form[^>]*id="download-form"[^>]*action="([^"]+)"', html_body)
    if not action:
        raise RuntimeError("no download form in interstitial")
    fields = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', html_body))
    url = action.group(1) + "?" + urllib.parse.urlencode(fields)
    with op.open(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=600) as r:
        body = r.read()
    if not body.startswith(b"%PDF-"):
        raise RuntimeError(f"still not a PDF (first bytes {body[:20]!r})")
    return body


def main():
    books = {str(b["id"]): b for b in json.load(open(os.path.join(OUT, "books.json")))["books"]}
    manifest = json.load(open(os.path.join(OUT, "manifest.json")))
    targets = [m for m in manifest if m["status"].startswith("failed: response is not a PDF")]
    print(f"retrying {len(targets)} items", flush=True)
    ok, fail = [], []
    for i, m in enumerate(targets, 1):
        item = books[str(m["id"])]
        dest = os.path.join(OUT, "files", f"{item['id']}-{item['slug']}.pdf")
        try:
            body = fetch_via_interstitial(item["drive_id"])
            with open(dest, "wb") as f:
                f.write(body)
            embed_pdf_metadata(dest, title=item["title"], author=item["author"] or "unknown",
                               subject=", ".join(item["labels"]),
                               keywords=", ".join(s._tags(item)),
                               publisher=item["publisher"] or "", publication_date=item["year"] or "",
                               write_xmp=True, backup=False)
            m["status"] = "downloaded+embedded (interstitial retry)"
            ok.append(item["id"])
            print(f"[{i}/{len(targets)}] OK {item['id']} {len(body)/1e6:.1f}MB", flush=True)
        except Exception as e:
            fail.append({"id": item["id"], "title": item["title"], "error": str(e)[:160]})
            print(f"[{i}/{len(targets)}] FAIL {item['id']}: {str(e)[:120]}", flush=True)
        time.sleep(1.5)
    json.dump(manifest, open(os.path.join(OUT, "manifest.json"), "w"), ensure_ascii=False, indent=1)
    json.dump(fail, open(os.path.join(OUT, "retry_failures.json"), "w"), ensure_ascii=False, indent=1)
    print(f"DONE ok={len(ok)} fail={len(fail)}", flush=True)


if __name__ == "__main__":
    main()
