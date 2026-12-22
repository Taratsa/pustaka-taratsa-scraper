"""Prepare the new anarchist EPUBs for upload.

Skips titles that already have an exact EPUB on Taratsa. For the rest, writes a
copy with dc:publisher set to the site's fallback "Perpustakaan Anarkis" (as in
the 4 Dec batch) and emits a catalog manifest for upload_sea.py.
The raw site EPUBs are not modified.
"""

import json
import os
import shutil

from pustaka.epub import embed_epub_metadata

SRC_DIR = "output/anarchist_check_20261209"
META_DIR = os.path.join(SRC_DIR, "meta")
PUBLISHER = "Perpustakaan Anarkis"

rows = json.load(open(os.path.join(SRC_DIR, "report.json")))
os.makedirs(META_DIR, exist_ok=True)

books, skipped = [], []
for r in rows:
    slug = r["slug"]
    if r.get("taratsa", {}).get("exact_epub"):
        skipped.append((r["title"], r["taratsa"]["exact_epub"]))
        continue
    if not r.get("epub_zip_ok"):
        skipped.append((r["title"], "bad epub"))
        continue
    src = os.path.join(SRC_DIR, "epub", slug + ".epub")
    dst = os.path.join(META_DIR, slug + ".epub")
    shutil.copy2(src, dst)
    o = r.get("opf", {})
    if not any(o.get("publisher", [])):
        embed_epub_metadata(dst, publisher=PUBLISHER)
    books.append({
        "slug": slug,
        "title": r["title"],
        "author": r.get("authors", ""),
        "file_path": os.path.abspath(dst),
    })

json.dump({"books": books}, open(os.path.join(SRC_DIR, "upload_manifest.json"), "w"), ensure_ascii=False, indent=1)
print("to upload:", len(books))
print("skipped:", len(skipped))
for t, why in skipped:
    print("  SKIP", t, why)
