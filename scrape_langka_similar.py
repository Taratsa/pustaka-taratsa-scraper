#!/usr/bin/env python3
"""Find Langka entries similar to WB-00087 (Atria / Thung archive / Wanita Baperki)
and record, per entry: access label, Sumber, any external source URL, and the
JSON-LD. Read-only, one request at a time, identified UA. Does NOT fetch
/baca (supporter-gated reader)."""
import json, re, sys, time
from pathlib import Path
import requests
from bs4 import BeautifulSoup

OUT = Path("output/langka_similar"); OUT.mkdir(parents=True, exist_ok=True)
UA = "PustakaTaratsa-Archiver/1.0 (+https://pustaka.taratsa.id; non-commercial digital library)"
BASE = "https://langka.logosid.app"
s = requests.Session(); s.headers["User-Agent"] = UA

QUERIES = [
    "Archief Sin Nio Thung", "Thung Sin Nio", "Atria Institute Gender Equality",
    "Wanita Baperki", "Atria IAV archief", "Betsy Thung",
]

def ids_from_search(q: str, pages: int = 3) -> list[str]:
    found = []
    for page in range(1, pages + 1):
        r = s.get(f"{BASE}/cari", params={"q": q, "hal": page}, timeout=60)
        if r.status_code != 200:
            break
        ids = re.findall(r'href="/i/([A-Z]{1,4}-\d{3,6}(?:-\d{3})?)"', r.text)
        ids = list(dict.fromkeys(ids))
        if not ids:
            break
        found += [i for i in ids if i not in found]
        time.sleep(1.0)
    return found

def detail(doc_id: str) -> dict:
    r = s.get(f"{BASE}/i/{doc_id}", timeout=60)
    soup = BeautifulSoup(r.text, "html.parser")
    row = {"id": doc_id, "http": r.status_code}
    h1 = soup.find("h1"); row["title"] = h1.get_text(" ", strip=True) if h1 else ""
    for sc in soup.find_all("script", type="application/ld+json"):
        try:
            ld = json.loads(sc.string or "{}")
        except Exception:
            continue
        row["ld_author"] = (ld.get("author") or {}).get("name", "") if isinstance(ld.get("author"), dict) else ld.get("author", "")
        row["ld_date"] = ld.get("datePublished", "")
        row["isBasedOn"] = (ld.get("isBasedOn") or {}).get("url") if isinstance(ld.get("isBasedOn"), dict) else None
    def field(label):
        el = soup.find(string=re.compile(rf"^\s*{label}\s*$"))
        if el and el.parent:
            nxt = el.parent.find_next_sibling()
            return nxt.get_text(" ", strip=True) if nxt else ""
        return ""
    row["sumber"] = field("Sumber"); row["koleksi"] = field("Koleksi")
    row["teks"] = field("Teks"); row["bahasa"] = field("Bahasa"); row["halaman"] = field("Halaman")
    text = soup.get_text(" ", strip=True)
    row["access"] = ("supporter-gated" if re.search(r"untuk pendukung Langka", text) else
                     "open-reader" if re.search(r"Bisa dibaca|Baca di situs", text) else "unknown")
    ext = []
    for a in soup.find_all("a", href=True):
        h = a["href"]
        if h.startswith("http") and "logosid.app" not in h and "cloudflarestorage" not in h:
            ext.append(h)
    row["external_links"] = list(dict.fromkeys(ext))[:12]
    return row

def main():
    ids = []
    for q in QUERIES:
        got = ids_from_search(q)
        print(f"search {q!r}: {len(got)}", flush=True)
        ids += [i for i in got if i not in ids]
    print(f"unique candidate ids: {len(ids)}", flush=True)
    rows = []
    for n, doc_id in enumerate(ids, 1):
        try:
            rows.append(detail(doc_id))
        except Exception as exc:
            rows.append({"id": doc_id, "error": f"{type(exc).__name__}: {exc}"})
        time.sleep(1.0)
    (OUT / "similar.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    from collections import Counter
    print("access:", Counter(r.get("access") for r in rows))
    print("with external link:", sum(1 for r in rows if r.get("external_links")))
    print("with isBasedOn:", sum(1 for r in rows if r.get("isBasedOn")))

if __name__ == "__main__":
    main()
