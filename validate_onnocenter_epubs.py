"""Validate built OnnoWiki EPUBs: container structure + Dublin Core completeness.

Checks per EPUB:
  - zip opens; first entry is 'mimetype' stored uncompressed with the exact EPUB string
  - META-INF/container.xml points at an existing OPF
  - OPF, nav, content are well-formed XML
  - required dc: fields present and non-empty: identifier, title, language, creator,
    publisher, source, rights, date
  - dc:description and dc:subject are reported as "present" but optional
  - spine references an existing manifest item
Writes output/onnocenter/validation.json and prints a summary.
"""

import json
import os
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter

DC = "{http://purl.org/dc/elements/1.1/}"
OPF = "{http://www.idpf.org/2007/opf}"
REQUIRED = ["identifier", "title", "language", "creator", "publisher", "source", "rights", "date"]
OPTIONAL = ["description", "subject"]


def check(path):
    errs, missing, present_opt = [], Counter(), Counter()
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile as e:
        return {"file": path, "errors": [f"bad zip: {e}"]}
    names = z.namelist()
    first = z.infolist()[0]
    if first.filename != "mimetype" or first.compress_type != zipfile.ZIP_STORED:
        errs.append("mimetype not first/stored")
    if z.read("mimetype").decode("ascii") != "application/epub+zip":
        errs.append("mimetype content wrong")
    try:
        cont = ET.fromstring(z.read("META-INF/container.xml"))
        rf = cont.find(".//{urn:oasis:names:tc:opendocument:xmlns:container}rootfile")
        opf_path = rf.get("full-path")
    except Exception as e:
        return {"file": path, "errors": errs + [f"container: {e}"]}
    if opf_path not in names:
        errs.append(f"opf missing: {opf_path}")
        return {"file": path, "errors": errs}
    try:
        root = ET.fromstring(z.read(opf_path))
    except ET.ParseError as e:
        errs.append(f"opf not well-formed: {e}")
        return {"file": path, "errors": errs}
    md = root.find(OPF + "metadata")
    for f in REQUIRED:
        vals = [e.text.strip() for e in md.findall(DC + f) if e.text and e.text.strip()]
        if not vals:
            missing[f] += 1
    for f in OPTIONAL:
        if any(e.text and e.text.strip() for e in md.findall(DC + f)):
            present_opt[f] += 1
    manifest_ids = {i.get("id"): i.get("href") for i in root.iter(OPF + "item")}
    for ref in root.iter(OPF + "itemref"):
        if ref.get("idref") not in manifest_ids:
            errs.append(f"spine idref missing: {ref.get('idref')}")
    base = os.path.dirname(opf_path)
    for href in manifest_ids.values():
        p = os.path.normpath(os.path.join(base, href)).replace("\\", "/")
        if p not in names:
            errs.append(f"manifest href missing: {p}")
            continue
        if href.endswith((".xhtml", ".html")):
            try:
                ET.fromstring(z.read(p))
            except ET.ParseError as e:
                errs.append(f"{href} not well-formed: {e}")
    return {"file": path, "errors": errs,
            "missing_required": sorted(missing), "optional_present": sorted(present_opt)}


def main():
    d = sys.argv[1] if len(sys.argv) > 1 else "output/onnocenter/epub"
    files = sorted(os.path.join(d, f) for f in os.listdir(d) if f.endswith(".epub"))
    results = [check(p) for p in files]
    bad = [r for r in results if r["errors"] or r.get("missing_required")]
    miss = Counter(f for r in results for f in r.get("missing_required", []))
    opt = Counter(f for r in results for f in r.get("optional_present", []))
    print(f"epubs: {len(files)}  failing: {len(bad)}")
    print("missing required fields:", dict(miss) or "none")
    print("optional fields present:", {k: f"{v}/{len(files)}" for k, v in opt.items()})
    for r in bad[:15]:
        print("  BAD", os.path.basename(r["file"]), r["errors"], r.get("missing_required"))
    with open("output/onnocenter/validation.json", "w", encoding="utf-8") as f:
        json.dump({"total": len(files), "failing": len(bad), "results": results}, f, ensure_ascii=False, indent=1)
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
