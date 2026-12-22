"""Parity: match harvested Langka item metadata against the local Pustaka OPDS title index.
Labels: exact | variant | missing | no_title. Read-only. Works on whatever is harvested so far.
Normalisation follows pustaka-taratsa-upload references/opds-catalogue-index.md."""
import json, os, re, unicodedata, collections, sys
ROOT = os.path.dirname(os.path.abspath(__file__))

def norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"&", " and ", s.casefold())
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def main_title(s):
    return re.split(r"\s+[:;]\s+|\s+/\s+", s or "", maxsplit=1)[0].strip()

def title_of(ld):
    t = ld.get("name") or ld.get("headline") or ""
    return re.sub(r"\s+p\.\d+$", "", t).strip()

idx, idx_main, titles = {}, {}, []
for line in open(f"{ROOT}/pustaka_index.jsonl", encoding="utf-8"):
    for e in json.loads(line)["entries"]:
        k = norm(e["title"])
        idx.setdefault(k, []).append(e["book_id"])
        idx_main.setdefault(norm(main_title(e["title"])), []).append(e["book_id"])
        titles.append(k)
print("pustaka index entries:", len(titles), "distinct titles:", len(idx), file=sys.stderr)

MONTHS = {m: i for i, m in enumerate(
    ["januari", "februari", "maret", "april", "mei", "juni", "juli", "agustus",
     "september", "oktober", "november", "desember"], 1)}
MONTHS.update({"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8,
               "sep": 9, "oct": 10, "okt": 10, "nov": 11, "dec": 12, "des": 12, "mei": 5})

def date_key(s):
    """Return ISO yyyy-mm-dd from either 1923-07-01 or '1 Juli 1923' forms, else None."""
    s = s or ""
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", s)
    if m and m.group(2).lower() in MONTHS:
        return f"{m.group(3)}-{MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    return None

idx_full = {}
for line in open(f"{ROOT}/pustaka_index.jsonl", encoding="utf-8"):
    for e in json.loads(line)["entries"]:
        idx_full.setdefault(norm(main_title(e["title"])), []).append(e)

def variant_hits(t):
    """Same paper (main title) AND same full date -> a variant; paper name alone is not a match."""
    d = date_key(t)
    if not d:
        return []
    return [e for e in idx_full.get(norm(main_title(t)), []) if date_key(e["title"]) == d]

rows = {}
for line in open(f"{ROOT}/items.jsonl", encoding="utf-8"):
    r = json.loads(line)
    if r.get("status") == 200 and isinstance(r.get("ld"), dict):
        rows[r["id"]] = r   # de-dup on id
verdicts = collections.Counter(); out = []
for rid, r in rows.items():
    t = title_of(r["ld"])
    if not t:
        v, how, ids = "no_title", None, []
    else:
        k = norm(t)
        if k in idx:
            v, how, ids = "exact", "full", idx[k]
        elif variant_hits(t):
            hits = variant_hits(t)
            v, how, ids = "variant", "main_with_date", [e["book_id"] for e in hits]
        else:
            v, how, ids = "missing", None, []
    verdicts[v] += 1
    out.append({"id": rid, "title": t, "verdict": v, "how": how, "book_ids": ids,
                "source": (r["ld"].get("isBasedOn") or {}).get("name") if isinstance(r["ld"].get("isBasedOn"), dict) else None})
with open(f"{ROOT}/parity.jsonl", "w", encoding="utf-8") as fh:
    for o in out: fh.write(json.dumps(o, ensure_ascii=False) + "\n")
n = len(rows)
print(f"langka harvested (valid JSON-LD): {n}")
for k in ("exact", "variant", "missing", "no_title"):
    print(f"  {k:9s} {verdicts[k]:7d}  {verdicts[k]/max(n,1):6.1%}")
