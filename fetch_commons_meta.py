#!/usr/bin/env python3
"""Re-fetch Commons file pages and store licence text + description/author/date/source per file.
Pages only (/wiki/File:...), no media. Serial, 1.2 s delay, honest UA."""
import html, json, re, sys, time, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).parent / "output" / "langka_colonial"
OUT = ROOT / "originals" / "commons_meta.jsonl"
UA = "PustakaTaratsa-Archiver/1.0 (https://pustaka.taratsa.id; non-commercial digital library; respects robots.txt)"


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def parse(t):
    d = {}
    i = t.find('<table class="fileinfotpl-type-information'); j = t.find("</table>", i)
    for k, v in re.findall(r'<td id="fileinfotpl&#95;(\w+)"[^>]*>.*?</td>\s*<td[^>]*>(.*?)</td>', t[i:j], re.S):
        d[k] = clean(v)
    m = re.search(r'id="Licensing">.*?(?=<h2|<div class="mw-heading)', t, re.S)
    seg = t[t.find('id="Licensing"'):]
    seg = re.sub(r"<(script|style).*?</\1>", "", seg[:12000], flags=re.S)
    txt = clean(re.sub(r"<img[^>]*>", "", seg))
    lic = re.search(r"This (?:file|work) is (?:licensed|in the public domain|released)[^.]*\.", txt)
    d["licence_text"] = lic.group(0) if lic else None
    u = re.search(r"https://creativecommons\.org/(?:licenses|publicdomain)/[^\s\"<]+", txt)
    d["licence_url"] = u.group(0) if u else None
    d["licence_tpl"] = sorted({clean(x) for x in re.findall(r'class="licensetpl_short"[^>]*>(.*?)</span>', t)})
    d["categories_lic"] = sorted(set(re.findall(r'href="/wiki/Category:((?:CC|PD)[^"#]*)"', t)))
    return d


def main():
    T = json.load(open(ROOT / "targets.json"))["commons"]
    seen = set()
    if OUT.exists():
        seen = {json.loads(l)["url"] for l in OUT.open()}
    with OUT.open("a") as f:
        for n, u in enumerate(T, 1):
            if u in seen: continue
            for a in range(4):
                try:
                    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=60) as r:
                        t = r.read().decode("utf8", "replace"); st = r.status
                    break
                except urllib.error.HTTPError as e:
                    st = e.code; t = ""
                    if e.code in (429, 503):
                        time.sleep(int(e.headers.get("Retry-After", 30)) if (e.headers.get("Retry-After") or "").isdigit() else 30 * (a + 1)); continue
                    break
                except Exception as e:
                    print("ERR", e, flush=True); st = 0; t = ""; time.sleep(5)
            rec = {"url": u, "status": st}
            if st == 200: rec.update(parse(t))
            f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
            if n % 25 == 0: print(n, "/", len(T), flush=True)
            time.sleep(1.2)
    print("done", flush=True)


main()
