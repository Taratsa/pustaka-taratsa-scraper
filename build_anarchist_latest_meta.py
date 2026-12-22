#!/usr/bin/env python3
"""Download the new id.anarchistlibraries.net EPUBs and embed Taratsa metadata.

Same metadata shape as the previous batch (output/anarchist_id_new/meta):
creator / subject / title / date / language / source / description / publisher,
written into the site's own OPF so the reader keeps its structure.
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import time
import unicodedata
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output", "anarchist_latest")
RAW = os.path.join(OUT, "epub")
META = os.path.join(OUT, "meta")
UA = "Hermes-Upload/1.0"
BASE = "https://id.anarchistlibraries.net"
RETRIEVED = time.strftime("%d/%m/%Y")


def get(url: str, timeout: int = 180) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def esc(v: str) -> str:
    return html.escape(v or "", quote=False)


def year_of(pubdate: str) -> str:
    m = re.search(r"(19|20)\d{2}", pubdate or "")
    return f"{m.group(0)}-01-01" if m else str(time.time())[:4] + "-01-01"


def fold_title(v: str) -> str:
    v = unicodedata.normalize("NFKD", html.unescape(v or ""))
    v = "".join(c for c in v if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", v).strip().lower()


def rewrite_opf(opf: str, row: dict) -> str:
    fields = {
        "creator": f'<dc:creator opf:role="aut">{esc(row["author"])}</dc:creator>',
        "subject": f'<dc:subject>{esc(row["topics"])}</dc:subject>' if row.get("topics") else "",
        "title": f'<dc:title>{esc(row["title"])}</dc:title>',
        "date": f'<dc:date>{row["date"]}</dc:date>',
        "language": f'<dc:language>{row["lang_code"]}</dc:language>',
        "source": f'<dc:source>{esc(row["source_line"])}</dc:source>',
        "description": f'<dc:description>{esc(row["description"])}</dc:description>',
        "publisher": f'<dc:publisher id="dc-publisher">{esc(row["publisher"])}</dc:publisher>',
    }
    # Some books close <opf:metadata>, others plain <metadata>.
    m = re.search(r"</(?:opf:)?metadata>", opf)
    if not m:
        return opf
    head, tail = opf[: m.start()], opf[m.start():]
    for tag in ("creator", "subject", "title", "date", "language", "source", "description", "publisher"):
        head = re.sub(r"<dc:%s\b[^>]*>.*?</dc:%s>\s*" % (tag, tag), "", head, flags=re.S)
        head = re.sub(r"<dc:%s\b[^>]*/>\s*" % tag, "", head)
    block = "\n    " + "\n    ".join(v for v in fields.values() if v) + "\n  "
    return head.rstrip() + block + tail


def repack(src: str, dst: str, opf_name: str, new_opf: str) -> None:
    with zipfile.ZipFile(src) as zin:
        names = zin.namelist()
        order = ["mimetype"] + [n for n in names if n != "mimetype"]
        with zipfile.ZipFile(dst, "w") as zout:
            for n in order:
                data = zin.read(n)
                if n == opf_name:
                    data = new_opf.encode("utf-8")
                if n == "mimetype":
                    zout.writestr(zipfile.ZipInfo("mimetype"), data, zipfile.ZIP_STORED)
                else:
                    zout.writestr(n, data, zipfile.ZIP_DEFLATED)


def main() -> int:
    os.makedirs(RAW, exist_ok=True)
    os.makedirs(META, exist_ok=True)
    details = {r["slug"]: r for r in json.load(open(os.path.join(OUT, "details.json"), encoding="utf-8"))}
    miss = [m["slug"] for m in json.load(open(os.path.join(OUT, "check.json"), encoding="utf-8"))["miss"]]

    rows, bad = [], []
    for i, slug in enumerate(miss, 1):
        d = details[slug]
        raw = os.path.join(RAW, f"{slug}.epub")
        if not os.path.exists(raw):
            try:
                data = get(f"{BASE}/library/{slug}.epub")
            except Exception as exc:  # noqa: BLE001
                bad.append((slug, f"download {exc}"))
                print("DL FAIL", slug, exc, flush=True)
                continue
            if not data.startswith(b"PK"):
                bad.append((slug, "not a zip"))
                continue
            open(raw, "wb").write(data)
            time.sleep(1.5)

        author = d["authors"] or "Anonim"
        publisher = d["publication"] or "Perpustakaan Anarkis"
        lang_name = d["language"] or "Indonesia"
        lang_code = {"Indonesia": "id", "English": "en", "Spanish": "es"}.get(lang_name, "id")
        rowh = {
            "slug": slug,
            "title": d["title"],
            "author": author,
            "publisher": publisher,
            "date": year_of(d["pubdate"]),
            "source_url": d["source_url"],
            "language": lang_name,
            "lang_code": lang_code,
            "topics": d["topics"],
            "source_line": f"Retrieved on {RETRIEVED} from {d['source_url']}" if d["source_url"]
            else f"Retrieved on {RETRIEVED} from {BASE}/library/{slug}",
            "description": (
                (d["notes"] + " " if d["notes"] else "")
                + f"Sumber: {d['source_url'] or BASE + '/library/' + slug}"
            ).strip(),
        }

        try:
            with zipfile.ZipFile(raw) as z:
                names = z.namelist()
                opf_name = next(n for n in names if n.endswith(".opf"))
                opf = z.read(opf_name).decode("utf-8", "replace")
            new_opf = rewrite_opf(opf, rowh)
            dst = os.path.join(META, f"{slug}.epub")
            repack(raw, dst, opf_name, new_opf)
            with zipfile.ZipFile(dst) as z:
                assert z.testzip() is None
                assert z.namelist()[0] == "mimetype"
                got = z.read(opf_name).decode()
                assert rowh["title"] in got or esc(rowh["title"]) in got
                assert rowh["author"] in got or esc(rowh["author"]) in got
        except Exception as exc:  # noqa: BLE001
            bad.append((slug, f"meta {exc}"))
            print("META FAIL", slug, exc, flush=True)
            continue

        rows.append(rowh)
        print(f"{i}/{len(miss)} {slug[:55]} | {rowh['author'][:28]} | {rowh['publisher'][:24]} | {rowh['date']}", flush=True)

    json.dump(rows, open(os.path.join(OUT, "manifest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(bad, open(os.path.join(OUT, "build_bad.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("prepared", len(rows), "bad", len(bad), bad[:5])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
