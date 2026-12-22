#!/usr/bin/env python3
"""Join downloaded originals (marxists.org PDFs, Wikimedia Commons PDFs) to their Langka records and write
output/langka_colonial/manifest.json. One row per downloaded PDF. No network access."""
import json, re, collections
from pathlib import Path

ROOT = Path(__file__).parent / "output" / "langka_colonial"
LANG = {"Jawa": "jv", "Belanda": "nl", "Indonesia": "id", "Inggris": "en", "Melayu": "ms", "Jerman": "de", "Prancis": "fr"}


def load(p):
    return [json.loads(l) for l in open(p)]


def licence_of(meta):
    """(short, text, url) from the Commons file page: licence URL first, then licence categories. Never invented."""
    cats = meta.get("categories_lic") or []
    url = meta.get("licence_url") or ""
    txt = meta.get("licence_text") or ""
    short = None
    m = re.search(r"creativecommons\.org/licenses/([a-z-]+)/(\d\.\d)", url)
    if m:
        short = "CC " + m.group(1).upper() + " " + m.group(2)
    elif any(c.startswith("CC-BY-SA-") for c in cats):
        short = next(c for c in cats if c.startswith("CC-BY-SA-")).replace("CC-BY-SA-", "CC BY-SA ")
    elif any(c.startswith(("PD", "CC-PD")) for c in cats):
        short = "Public domain (" + ", ".join(c for c in cats if c.startswith(("PD", "CC-PD"))) + ")"
    return short, txt, url


MON = {m: i + 1 for i, m in enumerate("January February March April May June July August September October November December".split())}


def iso_date(s):
    s = (s or "").strip()
    if re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", s): return s
    m = re.fullmatch(r"(\d{1,2}) ([A-Za-z]+) (\d{4})", s)
    if m and m.group(2) in MON: return f"{m.group(3)}-{MON[m.group(2)]:02d}-{int(m.group(1)):02d}"
    m = re.fullmatch(r"([A-Za-z]+) (\d{4})", s)
    if m and m.group(1) in MON: return f"{m.group(2)}-{MON[m.group(1)]:02d}"
    m = re.match(r"Still: (\d{4})", s)
    return m.group(1) if m else None


def resolve_commons_date(langka, src_raw, name):
    """-> (date, basis). Source page date wins only when it agrees with or refines Langka's."""
    lk = (langka or "").strip() or None
    src = iso_date(src_raw)
    if src_raw and not src and ";" in src_raw:            # multi-date field: keep Langka's (first) date, note it
        return lk, f"langka; source page lists several dates ({src_raw[:60]})"
    if src and lk:
        if src == lk: return src, "source page = langka"
        if src.startswith(lk): return src, "source page (more precise than langka)"
        if lk.startswith(src): return lk, "langka (more precise than source page)"
        return lk, f"CONFLICT kept langka; source page field says {src}"
    if src and not lk: return src, "source page"
    yrs = re.findall(r"(?<!\d)(1[6-9]\d\d)(?!\d)", name)
    if lk and yrs and lk[:4] == yrs[-1]: return lk, "langka; year also in source filename"
    if lk and src_raw: return lk, f"langka; source page says '{src_raw}'"
    return lk, "langka only (no date on source page)"


def date_from_name(path):
    m = re.match(r"(\d{4})(\d{2})(\d{2}) ", Path(path).name)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


def main():
    D = {d["id"]: d for d in load(ROOT / "detail.jsonl")}
    L = {d["id"]: d for d in load(ROOT / "list.jsonl")}
    by_src = collections.defaultdict(list)
    for d in D.values():
        if d.get("source_url"): by_src[d["source_url"]].append(d["id"])

    cmeta = {}
    p = ROOT / "originals" / "commons_meta.jsonl"
    if p.exists():
        cmeta = {r["url"]: r for r in load(p)}

    out = []
    # ---- Commons: one file <-> one Langka record
    for r in load(ROOT / "originals" / "commons.jsonl"):
        ids = by_src.get(r["url"], [])
        dl = r.get("download") or {}
        if not (isinstance(dl, dict) and dl.get("magic_pdf")): continue
        d = D[ids[0]]; ld = d["ld"]; cm = cmeta.get(r["url"], {})
        short, ltxt, lurl = licence_of(cm)
        _d, _b = resolve_commons_date(ld.get("datePublished"), cm.get("date"), r["url"].split("File:")[-1])
        out.append({
            "date_basis": _b,
            "source": "commons", "file": dl["path"], "sha256": dl["sha256"], "bytes": dl["bytes"],
            "langka_ids": ids, "primary_id": ids[0], "n_records": len(ids),
            "title": ld.get("name") or L[ids[0]]["title"],
            "author": (ld.get("author") or {}).get("name") if isinstance(ld.get("author"), dict) else ld.get("author"),
            "publisher": (ld.get("publisher") or {}).get("name") if isinstance(ld.get("publisher"), dict) else ld.get("publisher"),
            "date": _d, "lang_name": ld.get("inLanguage"), "lang": LANG.get(ld.get("inLanguage") or ""),
            "pages": ld.get("numberOfPages") or r.get("pages"), "description": ld.get("description"),
            "jenis": d["kv"].get("Jenis"), "koleksi": d["kv"].get("Koleksi"),
            "source_url": r["url"], "file_url": (r.get("file_url") or "").split("?")[0],
            "source_credit": d["kv"].get("Sumber"), "commons_desc": cm.get("desc"), "commons_src": cm.get("src"),
            "licence": short, "licence_text": ltxt, "licence_url": lurl, "licence_cats": cm.get("categories_lic"),
        })
    # ---- marxists PDFs: one file <-> many Langka article records; describe the ISSUE (the record with no -NNN suffix)
    for r in load(ROOT / "originals" / "marxists_fixed.jsonl"):
        if not (r.get("status") == 200 and r.get("magic_pdf")): continue
        ids = by_src.get(r["langka_url"], [])
        issue = [i for i in ids if not re.search(r"-\d+-\d+$", i) and len(i.split("-")) == 2] or ids
        d = D[issue[0]]; ld = d["ld"]
        out.append({
            "source": "marxists", "file": r["path"], "sha256": r["sha256"], "bytes": r["bytes"],
            "langka_ids": ids, "primary_id": issue[0], "n_records": len(ids),
            "title": ld.get("name") or L[issue[0]]["title"],
            "author": (ld.get("author") or {}).get("name") if isinstance(ld.get("author"), dict) else ld.get("author"),
            "date_basis": "source index page (year header + day/month) = filename date",
            "publisher": None, "date": ld.get("datePublished") or date_from_name(r["path"]), "lang_name": ld.get("inLanguage"),
            "lang": LANG.get(ld.get("inLanguage") or ""), "pages": ld.get("numberOfPages"),
            "description": ld.get("description"), "jenis": d["kv"].get("Jenis"), "koleksi": d["kv"].get("Koleksi"),
            "source_url": r["url"], "langka_source_url": r["langka_url"], "file_url": r["url"],
            "source_credit": d["kv"].get("Sumber"), "licence": None, "licence_text": None, "licence_url": None,
        })
    # Numbered parts of one document share a title; the uploader dedupes by title+format, so make each unique.
    import urllib.parse as _up
    cnt = collections.Counter(x["title"] for x in out)
    for x in out:
        if cnt[x["title"]] > 1:
            nm = _up.unquote(Path(x["file"]).name)
            mm = re.search(r"\((\d+)[_ ](\d+)\)", nm) or re.search(r"__(\d+)_(\d+)__", nm)
            if mm:
                x["title_base"] = x["title"]
                x["title"] = f"{x['title']} (bagian {mm.group(2)} dari {mm.group(1)})"
            else:
                x["title_base"] = x["title"]; x["title"] = f"{x['title']} [{x['primary_id']}]"
    json.dump(out, open(ROOT / "manifest.json", "w"), ensure_ascii=False, indent=1)
    c2 = collections.Counter(x["title"] for x in out)
    print("titles still shared:", sum(1 for t, n in c2.items() if n > 1))
    c = collections.Counter(x["source"] for x in out)
    print("manifest rows", len(out), dict(c))
    print("with author", sum(1 for x in out if x["author"]), "| with date", sum(1 for x in out if x["date"]),
          "| with lang", sum(1 for x in out if x["lang"]), "| with description", sum(1 for x in out if x["description"]),
          "| with licence", sum(1 for x in out if x["licence"]))
    import collections as _c
    print("date basis:", dict(_c.Counter(re.sub(r"\(.*|;.*|says.*", "", x["date_basis"]).strip() for x in out)))
    miss = [x["primary_id"] for x in out if not x["date"]]
    print("no date:", miss[:10])
    print("title==slug-like:", [x["title"] for x in out if re.fullmatch(r"[a-z0-9-]+", x["title"] or "")][:5])


main()
