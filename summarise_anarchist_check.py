import json, re, collections

rows = json.load(open("output/anarchist_check_20261209/report.json"))
ok = [r for r in rows if r.get("epub_zip_ok")]
print("rows", len(rows), "epub valid", len(ok), "detail!=200", [r["slug"] for r in rows if r.get("detail_http") != 200])
print("languages", dict(collections.Counter(r.get("language") for r in rows)))
dup = [r for r in rows if r.get("taratsa", {}).get("exact_epub")]
print("\nEXACT title+EPUB already on Taratsa:", len(dup))
for r in dup:
    print("  ", r["title"], "->", r["taratsa"]["exact_epub"])
other_fmt = [r for r in rows if r.get("taratsa", {}).get("exact_title") and not r["taratsa"].get("exact_epub")]
print("\nexact title but another format only:", len(other_fmt))
for r in other_fmt:
    print("  ", r["title"], r["taratsa"]["exact_title"])
err = [r for r in rows if r.get("taratsa", {}).get("error")]
print("\ncheck errors:", len(err), [r["slug"] for r in err])

new = [r for r in rows if r.get("epub_zip_ok") and not r.get("taratsa", {}).get("exact_epub") and not r.get("taratsa", {}).get("error")]
print("\nNEW (no exact EPUB on Taratsa):", len(new))
miss = collections.Counter()
for r in new:
    o = r.get("opf", {})
    for f in ("title", "creator", "publisher", "date", "language", "subject", "description", "source"):
        if not any(o.get(f, [])):
            miss[f] += 1
print("OPF fields missing across the 'new' set:", dict(miss) or "none")
print("no pubdate on page:", [r["slug"] for r in new if not r.get("pubdate")])
print("no authors on page:", [r["slug"] for r in new if not r.get("authors")])
print("titles with short length (<12 chars):", [r["title"] for r in new if len(r["title"]) < 12])
print("\nunreadable titles / empty:", [r["slug"] for r in rows if not r.get("title")])
print("\nsizes: max %.2f MB" % (max(r.get("epub_bytes", 0) for r in rows) / 1e6))
