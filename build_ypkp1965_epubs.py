#!/usr/bin/env python3
"""Build one EPUB per ypkp1965.org article.

Stages (idempotent, run in order):
  media   fetch /wp/v2/media rows for every featured_media id
  images  download every content + featured image, downscale, convert to WebP
  build   assemble output/ypkp_1965/epubs/<id>-<slug>.epub
  audit   strict structural audit of every built EPUB

Metadata contract (per Ardy, 2026-11-26):
  dc:creator    = YPKP 1965
  dc:publisher  = Yayasan Penelitian Korban Pembunuhan 1965/1966
  dc:language   = ind
  dc:date       = post date (YYYY-MM-DD)
  dc:source     = article URL
  dc:subject    = post categories
  dc:rights     = Hak Cipta Yayasan Penelitian Korban Pembunuhan 1965/1966

Images: max 1200 px wide, WebP. PNG screenshots go lossless so text stays
crisp; photographs go q=82. Every dc: field is written ASCII-clean except
the ones calibre-web accepts with Unicode; the uploader folds the rest.
"""
from __future__ import annotations

import argparse
import hashlib
import html as htmlmod
import json
import os
import re
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import requests
from lxml import etree, html as LH
from PIL import Image, ImageDraw, ImageFont, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "output", "ypkp_1965")
POSTS = os.path.join(OUT, "posts.jsonl")
MEDIA = os.path.join(OUT, "media.json")
IMGMAP = os.path.join(OUT, "images.json")
CACHE = os.path.join(OUT, "image_cache")
EPUBS = os.path.join(OUT, "epubs")
MANIFEST = os.path.join(OUT, "books_manifest.json")
SKIP = os.path.join(OUT, "skipped.json")

BASE = "https://ypkp1965.org"
UA = ("PustakaTaratsa-Archiver/1.0 "
      "(https://pustaka.taratsa.id; non-commercial digital library; "
      "respects robots.txt)")
AUTHOR = "YPKP 1965"
PUBLISHER = "Yayasan Penelitian Korban Pembunuhan 1965/1966"
RIGHTS = "Hak Cipta Yayasan Penelitian Korban Pembunuhan 1965/1966"
LANG = "ind"
MAX_W = 1200
FONT_BOLD = "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/TTF/DejaVuSans.ttf"

KEEP_ATTRS = {"href", "src", "alt", "title", "colspan", "rowspan",
              "datetime", "cite", "lang", "dir"}
DROP_TAGS = {"script", "style", "noscript", "canvas", "object", "embed",
             "form", "input", "button", "select", "textarea", "wbr", "map",
             "area", "svg", "video", "audio", "source"}
BLOCK_TAGS = {"p", "div", "section", "article", "aside", "footer",
              "blockquote", "figure", "figcaption", "ul", "ol", "li",
              "table", "tr", "td", "th", "tbody", "thead", "h1", "h2",
              "h3", "h4", "h5", "h6", "pre", "hr", "dl", "dt", "dd"}


# ---------------------------------------------------------------- helpers
def s_get(url: str, **kw) -> requests.Response:
    headers = kw.pop("headers", {})
    headers.setdefault("User-Agent", UA)
    return requests.get(url, headers=headers, timeout=kw.pop("timeout", 60), **kw)


def load_posts() -> list[dict]:
    rows = []
    with open(POSTS, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def clean_text(h: str) -> str:
    t = re.sub(r"<[^>]+>", " ", h or "")
    t = htmlmod.unescape(t)
    return re.sub(r"\s+", " ", t).strip()


def ascii_slug(s: str, maxlen: int = 70) -> str:
    import unicodedata
    s = s.replace("–", "-").replace("—", "-")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()
    return s[:maxlen].strip("-") or "artikel"


def norm_title(t: str) -> str:
    """Strip junk the CMS leaves on headlines (' *', stray dashes)."""
    t = clean_text(t)
    t = re.sub(r"\s*\*+\s*$", "", t)
    t = re.sub(r"^[\s\-–—:]+|[\s\-–—:]+$", "", t)
    return re.sub(r"\s+", " ", t).strip()


def first_sentence(text: str, limit: int = 120) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    m = re.match(r"(.{15,}?[.!?])\s", text)
    cand = m.group(1) if m else text
    if len(cand) > limit:
        cut = cand[:limit].rsplit(" ", 1)[0]
        cand = cut + "…"
    return cand.strip()


# ---------------------------------------------------------------- media
def stage_media() -> None:
    posts = load_posts()
    ids = sorted({p.get("featured_media") or 0 for p in posts} - {0})
    print(f"featured media ids: {len(ids)}")
    out: dict[str, dict] = {}
    if os.path.exists(MEDIA):
        out = json.load(open(MEDIA, encoding="utf-8"))
    todo = [i for i in ids if str(i) not in out]
    for n in range(0, len(todo), 60):
        chunk = todo[n:n + 60]
        r = s_get(f"{BASE}/wp-json/wp/v2/media",
                  params={"include": ",".join(map(str, chunk)), "per_page": 60,
                          "_fields": "id,source_url,alt_text,caption,"
                                     "media_details,media_type"})
        if r.status_code != 200:
            raise SystemExit(f"media http {r.status_code}: {r.text[:200]}")
        for m in r.json():
            det = m.get("media_details") or {}
            out[str(m["id"])] = {
                "url": m.get("source_url"),
                "alt": clean_text((m.get("alt_text") or "")),
                "caption": clean_text(((m.get("caption") or {}).get("rendered") or "")),
                "width": det.get("width"),
                "height": det.get("height"),
                "type": m.get("media_type"),
            }
        print(f"  media {len(out)}/{len(ids)}", flush=True)
        time.sleep(0.3)
    json.dump(out, open(MEDIA, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    missing = [i for i in ids if str(i) not in out]
    print(f"media saved: {len(out)} (missing {len(missing)})")


# ---------------------------------------------------------------- images
def pick_src(img) -> str:
    """Largest candidate from srcset when present, else src."""
    src = img.get("src") or ""
    srcset = img.get("srcset") or ""
    best, best_w = src, -1
    for part in srcset.split(","):
        part = part.strip()
        m = re.match(r"(\S+)\s+(\d+)w", part)
        if m and int(m.group(2)) > best_w:
            best, best_w = m.group(1), int(m.group(2))
    return best.strip()


def url_key(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()


def convert(src_bytes: bytes, max_w: int, quality: int = 82) -> tuple[bytes, int, int]:
    im = Image.open(BytesIO(src_bytes))
    im = ImageOps.exif_transpose(im)
    fmt = (im.format or "").upper()
    if im.mode in ("P", "LA"):
        im = im.convert("RGBA")
    if im.mode == "CMYK":
        im = im.convert("RGB")
    w, h = im.size
    if w > max_w:
        im = im.resize((max_w, max(1, round(h * max_w / w))), Image.LANCZOS)
        w, h = im.size
    buf = BytesIO()
    # Screenshots / diagrams: lossless keeps small text legible.
    lossless = fmt == "PNG" and len(src_bytes) < 400_000 and w <= max_w
    im.save(buf, "WEBP", quality=quality, method=6, lossless=lossless)
    return buf.getvalue(), w, h


def stage_images() -> None:
    os.makedirs(CACHE, exist_ok=True)
    posts = load_posts()
    media = json.load(open(MEDIA, encoding="utf-8")) if os.path.exists(MEDIA) else {}
    imap: dict[str, dict] = {}
    if os.path.exists(IMGMAP):
        imap = json.load(open(IMGMAP, encoding="utf-8"))

    urls: dict[str, int] = {}
    for p in posts:
        for src in re.findall(r"<img[^>]+src=\"([^\"]+)\"", p["content"]["rendered"]):
            urls.setdefault(htmlmod.unescape(src).replace("http://", "https://"), 1200)
        mid = str(p.get("featured_media") or "")
        if mid in media and media[mid].get("url"):
            urls.setdefault(media[mid]["url"].replace("http://", "https://"), 1200)
    print(f"unique image urls: {len(urls)}")

    todo = [u for u in urls if u not in imap]
    print(f"to fetch: {len(todo)}")

    def one(url: str):
        key = url_key(url)
        cache_path = os.path.join(CACHE, key + ".webp")
        for attempt in range(3):
            try:
                r = s_get(url, timeout=90)
                if r.status_code != 200:
                    return url, {"error": f"http {r.status_code}"}
                ctype = r.headers.get("Content-Type", "")
                if "image" not in ctype:
                    return url, {"error": f"ctype {ctype[:30]}"}
                data, w, h = convert(r.content, urls[url])
                with open(cache_path, "wb") as fh:
                    fh.write(data)
                return url, {"key": key, "w": w, "h": h, "bytes": len(data),
                             "orig_bytes": len(r.content), "ext": "webp"}
            except Exception as exc:  # noqa: BLE001
                if attempt == 2:
                    return url, {"error": f"{type(exc).__name__}: {exc}"[:120]}
                time.sleep(2 * (attempt + 1))

    with ThreadPoolExecutor(max_workers=6) as pool:
        for n, (url, meta) in enumerate(pool.map(one, todo), 1):
            imap[url] = meta
            if n % 50 == 0:
                json.dump(imap, open(IMGMAP, "w", encoding="utf-8"),
                          ensure_ascii=False, indent=0)
                ok = sum(1 for v in imap.values() if "key" in v)
                print(f"  {n}/{len(todo)} fetched; {ok} ok", flush=True)
    json.dump(imap, open(IMGMAP, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    ok = sum(1 for v in imap.values() if "key" in v)
    bad = {u: v for u, v in imap.items() if "error" in v}
    print(f"images ok={ok} failed={len(bad)}")
    tot = sum(v.get("orig_bytes", 0) for v in imap.values() if "key" in v)
    new = sum(v.get("bytes", 0) for v in imap.values() if "key" in v)
    print(f"original {tot/1e6:.1f} MB -> webp {new/1e6:.1f} MB")
    for u, v in list(bad.items())[:10]:
        print("  FAIL", u, v["error"])


# ---------------------------------------------------------------- content
def absolutize(href: str, base: str) -> str:
    if not href:
        return href
    if href.startswith(("http://", "https://", "mailto:", "#")):
        return href
    if href.startswith("//"):
        return "https:" + href
    from urllib.parse import urljoin
    return urljoin(base, href)


def iframe_to_link(el, base: str) -> str:
    src = absolutize(htmlmod.unescape(el.get("src") or ""), base)
    label = "Tautan media"
    if "youtube.com/embed/" in src or "youtube-nocookie" in src:
        vid = src.split("/embed/")[1].split("?")[0]
        return (f'<p class="media-link">Video: <a href="https://www.youtube.com/watch?v={vid}">'
                f'https://www.youtube.com/watch?v={vid}</a></p>')
    if "facebook.com/plugins" in src:
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(src).query)
        real = (q.get("href") or [src])[0]
        return f'<p class="media-link">Video Facebook: <a href="{real}">{real}</a></p>'
    if "wordpress.com" in src:
        return f'<p class="media-link">Tautan: <a href="{src}">{src}</a></p>'
    return f'<p class="media-link">Media: <a href="{src}">{src}</a></p>'


def clean_content(raw: str, base: str, used_images: list[dict]) -> str:
    frags = LH.fragments_fromstring(raw)
    root = etree.Element("div")
    for f in frags:
        if isinstance(f, str):
            text = f.strip()
            if text:
                p = etree.SubElement(root, "p")
                p.text = text
            continue
        root.append(f)

    # iframes -> links (replace in place)
    for el in list(root.iter("iframe")):
        parent = el.getparent()
        if parent is None:
            continue
        idx = parent.index(el)
        html_frag = iframe_to_link(el, base)
        try:
            new = LH.fragment_fromstring(html_frag)
        except Exception:  # noqa: BLE001
            new = etree.Element("p")
            new.text = "Media"
        parent.remove(el)
        parent.insert(idx, new)

    for el in list(root.iter()):
        if not isinstance(el.tag, str):
            continue
        tag = el.tag.lower()
        if tag in DROP_TAGS:
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
            continue
        if tag == "big":
            el.tag = "span"
        elif tag == "center":
            el.tag = "div"
        # attributes
        for a in list(el.attrib):
            if a not in KEEP_ATTRS:
                del el.attrib[a]
        if el.tag == "a" and el.get("href"):
            el.set("href", absolutize(htmlmod.unescape(el.get("href")), base))
        if el.tag == "img":
            src = absolutize(htmlmod.unescape(pick_src(el)), base)
            entry = next((e for e in used_images if e["url"] == src), None)
            if not entry:
                parent = el.getparent()
                if parent is not None:
                    parent.remove(el)
                continue
            el.set("src", entry["file"])
            el.set("alt", el.get("alt") or entry.get("alt") or "")
            el.attrib.pop("title", None)

    # drop empties (no text, no img/hr/br inside)
    for el in reversed(list(root.iter())):
        if not isinstance(el.tag, str) or el.tag not in BLOCK_TAGS:
            continue
        has_media = any(True for _ in el.iter("img")) or any(
            True for _ in el.iter("hr"))
        if not has_media and not (el.text or "").strip() and len(el) == 0:
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)

    xml = "".join(
        etree.tostring(child, method="xml", encoding="unicode")
        for child in root
    )
    # <figure> with only a caption-less image is fine; drop wrapper classes
    return xml


# ---------------------------------------------------------------- cover
def _wrap(draw, text, font, max_w):
    words, lines, cur = text.split(), [], ""
    for wd in words:
        trial = (cur + " " + wd).strip()
        if draw.textlength(trial, font=font) > max_w and cur:
            lines.append(cur)
            cur = wd
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def make_cover(title: str, image_path: str | None, out_path: str) -> None:
    """1200x1800 cover.

    A near-2:3 image goes full bleed. Anything else sits as a band across the
    top with the headline set below it, so landscape photos never end up as a
    thin strip between two empty bars.
    """
    W, H = 1200, 1800
    DARK = (22, 24, 28)
    if not image_path:
        canvas = Image.new("RGB", (W, H), DARK)
        d = ImageDraw.Draw(canvas)
        d.rectangle([90, 300, 108, 300 + 6], fill=(150, 34, 34))
        f_title = ImageFont.truetype(FONT_BOLD, 78)
        f_small = ImageFont.truetype(FONT_REG, 36)
        lines = _wrap(d, title, f_title, 920)[:14]
        y = 340
        for ln in lines:
            d.text((150, y), ln, font=f_title, fill=(240, 238, 232))
            y += 98
        d.text((150, 1560), "YPKP 1965", font=f_small, fill=(205, 202, 196))
        d.text((150, 1616), "Yayasan Penelitian Korban", font=f_small,
               fill=(150, 148, 142))
        d.text((150, 1664), "Pembunuhan 1965/1966", font=f_small,
               fill=(150, 148, 142))
        canvas.save(out_path, "WEBP", quality=88, method=6)
        return

    im = Image.open(image_path).convert("RGB")
    w, h = im.size
    ratio = w / h
    if abs(ratio - (W / H)) < 0.12:
        im = ImageOps.fit(im, (W, H), Image.LANCZOS, centering=(0.5, 0.35))
        im.save(out_path, "WEBP", quality=88, method=6)
        return

    # band: full width, at most 58% of the height, centre-cropped
    band_h = min(int(W / ratio), int(H * 0.58))
    band = ImageOps.fit(im, (W, band_h), Image.LANCZOS, centering=(0.5, 0.4))
    canvas = Image.new("RGB", (W, H), DARK)
    canvas.paste(band, (0, 0))
    d = ImageDraw.Draw(canvas)
    d.rectangle([0, band_h, W, band_h + 6], fill=(150, 34, 34))
    f_title = ImageFont.truetype(FONT_BOLD, 74)
    f_small = ImageFont.truetype(FONT_REG, 34)
    lines = _wrap(d, title, f_title, 1040)[:12]
    # centre the headline block in the space between the band and the footer
    block_h = len(lines) * 92
    avail = 1600 - band_h
    y = band_h + max(80, (avail - block_h) // 2)
    for ln in lines:
        if y > 1580:
            break
        d.text((80, y), ln, font=f_title, fill=(240, 238, 232))
        y += 92
    d.text((80, 1620), "YPKP 1965", font=f_small, fill=(205, 202, 196))
    d.text((80, 1672), "Yayasan Penelitian Korban Pembunuhan 1965/1966",
           font=f_small, fill=(150, 148, 142))
    canvas.save(out_path, "WEBP", quality=88, method=6)


# ---------------------------------------------------------------- epub
CSS = """@charset "utf-8";
body { font-family: Georgia, "Times New Roman", serif; line-height: 1.55;
       margin: 0 6%; color: #1b1b1b; }
h1, h2, h3, h4, h5, h6 { font-family: "Helvetica Neue", Arial, sans-serif;
       line-height: 1.25; margin: 1.4em 0 0.5em; }
h1 { font-size: 1.7em; }
h2 { font-size: 1.4em; }
h3 { font-size: 1.2em; }
p { margin: 0 0 0.85em; text-align: justify; }
blockquote { margin: 1em 1.5em; padding-left: 1em;
             border-left: 3px solid #b0aca4; color: #333; font-style: italic; }
figure { margin: 1.2em 0; text-align: center; }
img { max-width: 100%; height: auto; }
figcaption { font-size: 0.85em; color: #555; margin-top: 0.4em; }
a { color: #7a1f1f; text-decoration: underline; }
table { border-collapse: collapse; margin: 1em 0; font-size: 0.9em; width: 100%; }
td, th { border: 1px solid #ccc; padding: 0.35em 0.5em; vertical-align: top; }
hr { border: 0; border-top: 1px solid #ccc; margin: 1.5em 0; }
.media-link { font-family: sans-serif; font-size: 0.9em; margin: 1em 0;
              padding: 0.6em 0.8em; background: #f2f0ec; }
.titlepage { text-align: center; margin-top: 18%; }
.titlepage h1 { font-size: 2em; margin-bottom: 0.3em; }
.titlepage .date { color: #666; font-family: sans-serif; font-size: 0.95em; }
.titlepage .pub { margin-top: 3em; font-family: sans-serif; font-size: 0.9em;
                  color: #444; }
.colophon { font-family: sans-serif; font-size: 0.85em; color: #444;
            margin-top: 3em; border-top: 1px solid #ccc; padding-top: 1em; }
.cover { margin: 0; padding: 0; text-align: center; }
.cover img { max-width: 100%; max-height: 100%; }
"""


def xhtml(title: str, body: str, css: bool = True) -> str:
    link = '<link rel="stylesheet" type="text/css" href="style.css"/>' if css else ""
    return ("<?xml version=\"1.0\" encoding=\"utf-8\"?>\n"
            "<!DOCTYPE html>\n"
            "<html xmlns=\"http://www.w3.org/1999/xhtml\" "
            "xmlns:epub=\"http://www.idpf.org/2007/ops\" xml:lang=\"id\" lang=\"id\">\n"
            "<head><meta charset=\"utf-8\"/><title>"
            f"{htmlmod.escape(title)}</title>{link}</head>\n"
            f"<body>\n{body}\n</body></html>\n")


def esc(s: str) -> str:
    return htmlmod.escape(s, quote=True)


def build_epub(post: dict, media: dict, imap: dict, title: str,
               out_path: str) -> dict:
    slug = post["slug"]
    body_html, used = [], []
    unresolved = 0
    # images live in OEBPS/images/<sha1>.webp (dedup per book)
    for src in re.findall(r"<img[^>]+src=\"([^\"]+)\"", post["content"]["rendered"]):
        url = htmlmod.unescape(src).replace("http://", "https://")
        url = absolutize(url, post["link"])
        meta = imap.get(url) or imap.get(url.replace("https://", "http://"))
        if not meta or "key" not in meta:
            unresolved += 1
            continue
        fname = f"images/{meta['key']}.webp"
        if not any(e["file"] == fname for e in used):
            used.append({"url": url, "file": fname, "key": meta["key"],
                         "alt": "", "bytes": meta["bytes"]})

    body = clean_content(post["content"]["rendered"], post["link"], used)
    # inline images referenced by clean_content must exist in `used`; it
    # skips any it cannot resolve, so the two stay consistent.

    date = post["date"][:10]
    dparts = date.split("-")
    human_date = f"{dparts[2]}-{dparts[1]}-{dparts[0]}"
    desc = clean_text((post.get("excerpt") or {}).get("rendered") or "")
    desc = re.sub(r"^\(Waktu baca[^)]*\)\s*", "", desc).strip()
    if len(desc) < 40:
        desc = clean_text(body)[:400]
        desc = re.sub(r"^\(Waktu baca[^)]*\)\s*", "", desc).strip()

    # cover source: featured image, else first inline image, else generated
    cover_src = None
    mid = str(post.get("featured_media") or "")
    m = media.get(mid) or {}
    if m.get("url"):
        mm = imap.get(m["url"].replace("http://", "https://"))
        if mm and "key" in mm:
            cover_src = os.path.join(CACHE, mm["key"] + ".webp")
    if not cover_src and used:
        cover_src = os.path.join(CACHE, used[0]["key"] + ".webp")

    cover_tmp = out_path + ".cover.webp"
    make_cover(title, cover_src, cover_tmp)

    cats = []
    catmap = {c["id"]: c["name"] for c in
              json.load(open(os.path.join(OUT, "categories.json"), encoding="utf-8"))}
    for cid in post.get("categories") or []:
        name = catmap.get(cid)
        if name and name.lower() not in ("uncategorized", "tak berkategori"):
            cats.append(clean_text(name))

    titlepage = (
        '<div class="titlepage">'
        f"<h1>{esc(title)}</h1>"
        f'<p class="date">{esc(human_date)}</p>'
        f"<p>{esc(AUTHOR)}</p>"
        f'<p class="pub">{esc(PUBLISHER)}</p>'
        "</div>"
        '<div class="colophon">'
        f"<p>Sumber: <a href=\"{esc(post['link'])}\">{esc(post['link'])}</a></p>"
        f"<p>{esc(RIGHTS)}. Arsip daring Pustaka Taratsa.</p>"
        "</div>"
    )

    nav = (
        '<nav epub:type="toc" id="toc"><h1>Daftar Isi</h1><ol>'
        f'<li><a href="titlepage.xhtml">{esc(title)}</a></li>'
        '<li><a href="article.xhtml">Artikel</a></li>'
        "</ol></nav>"
    )

    # ---- write zip
    tmp = out_path + ".part"
    with zipfile.ZipFile(tmp, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip",
                   compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0" encoding="UTF-8"?>\n'
                   '<container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                   '<rootfiles><rootfile full-path="OEBPS/content.opf" '
                   'media-type="application/oebps-package+xml"/></rootfiles>'
                   '</container>', compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/style.css", CSS, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/cover.webp", open(cover_tmp, "rb").read(),
                   compress_type=zipfile.ZIP_STORED)
        z.writestr("OEBPS/cover.xhtml",
                   xhtml(title, '<div class="cover"><img src="cover.webp" alt="'
                         + esc(title) + '"/></div>'),
                   compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/titlepage.xhtml", xhtml(title, titlepage),
                   compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/article.xhtml",
                   xhtml(title, '<div class="article">\n' + body + "\n</div>"),
                   compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/nav.xhtml", xhtml("Daftar Isi", nav),
                   compress_type=zipfile.ZIP_DEFLATED)

        images_manifest = []
        for e in used:
            data = open(os.path.join(CACHE, e["key"] + ".webp"), "rb").read()
            z.writestr("OEBPS/" + e["file"], data, compress_type=zipfile.ZIP_STORED)
            images_manifest.append((e["file"], os.path.basename(e["file"])))
        if cover_src:
            z.writestr("OEBPS/images/cover-src.webp", open(cover_src, "rb").read(),
                       compress_type=zipfile.ZIP_STORED)

        # NCX
        ncx = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
            f'<head><meta name="dtb:uid" content="{esc(post["link"])}"/>'
            '<meta name="dtb:depth" content="1"/></head>'
            f'<docTitle><text>{esc(title)}</text></docTitle>'
            '<navMap><navPoint id="np1" playOrder="1">'
            f'<navLabel><text>{esc(title)}</text></navLabel>'
            '<content src="titlepage.xhtml"/></navPoint>'
            '<navPoint id="np2" playOrder="2"><navLabel><text>Artikel</text>'
            '</navLabel><content src="article.xhtml"/></navPoint></navMap></ncx>'
        )
        z.writestr("OEBPS/toc.ncx", ncx, compress_type=zipfile.ZIP_DEFLATED)

        subj = "".join(f"<dc:subject>{esc(c)}</dc:subject>" for c in cats[:8])
        opf = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
            'unique-identifier="bookid" xml:lang="id">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:identifier id="bookid">{esc(post["link"])}</dc:identifier>'
            f"<dc:title>{esc(title)}</dc:title>"
            f"<dc:creator>{esc(AUTHOR)}</dc:creator>"
            f"<dc:publisher>{esc(PUBLISHER)}</dc:publisher>"
            f"<dc:date>{date}</dc:date>"
            f"<dc:language>{LANG}</dc:language>"
            f"<dc:description>{esc(desc)}</dc:description>"
            f"<dc:rights>{esc(RIGHTS)}</dc:rights>"
            f"<dc:source>{esc(post['link'])}</dc:source>"
            f"{subj}"
            '<meta property="dcterms:modified">2026-11-26T00:00:00Z</meta>'
            '<meta name="generator" content="pustaka-taratsa-scraper"/>'
            "</metadata><manifest>"
            '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" '
            'properties="nav"/>'
            '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
            '<item id="css" href="style.css" media-type="text/css"/>'
            '<item id="cover-img" href="cover.webp" media-type="image/webp" '
            'properties="cover-image"/>'
            '<item id="cover" href="cover.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="titlepage" href="titlepage.xhtml" '
            'media-type="application/xhtml+xml"/>'
            '<item id="article" href="article.xhtml" '
            'media-type="application/xhtml+xml"/>'
            + "".join(f'<item id="i{n}" href="{href}" media-type="image/webp"/>'
                      for n, (href, _) in enumerate(images_manifest))
            + "</manifest><spine toc=\"ncx\">"
            '<itemref idref="cover"/><itemref idref="titlepage"/>'
            '<itemref idref="article"/></spine>'
            '<guide><reference type="cover" title="Sampul" href="cover.xhtml"/>'
            '<reference type="text" title="Artikel" href="article.xhtml"/>'
            "</guide></package>"
        )
        z.writestr("OEBPS/content.opf", opf, compress_type=zipfile.ZIP_DEFLATED)

    os.replace(tmp, out_path)
    os.unlink(cover_tmp)
    return {"title": title, "date": date, "desc": desc, "categories": cats,
            "images": len(used), "images_missing": unresolved,
            "bytes": os.path.getsize(out_path)}


def stage_build(force: bool = False, only: set[int] | None = None) -> None:
    os.makedirs(EPUBS, exist_ok=True)
    posts = load_posts()
    media = json.load(open(MEDIA, encoding="utf-8"))
    imap = json.load(open(IMGMAP, encoding="utf-8"))

    # Posts the CMS stored with an empty title. 1224 derives from its own
    # <h2>; these two have no heading anywhere, so the title is taken from
    # the article's own source credit (1840) and its lede sentence (1165).
    overrides = {
        1840: "Madu Berapa (Historia.Id, 28 Januari 2011)",
        1165: ("Meski sudah didesak sejumlah pihak, pemerintah tetap pada "
               "keputusannya untuk tidak meminta maaf atas tragedi 1965"),
    }

    # titles: strip junk, derive when empty, disambiguate duplicates by date
    titles: dict[int, str] = {}
    basis: dict[int, str] = {}
    for p in posts:
        t = norm_title(p["title"]["rendered"])
        if not t and p["id"] in overrides:
            titles[p["id"]] = overrides[p["id"]]
            basis[p["id"]] = "manual-override"
            continue
        if not t:
            hs = [clean_text(h) for h in
                  re.findall(r"<h[1-3][^>]*>(.*?)</h[1-3]>",
                             p["content"]["rendered"], re.S)]
            hs = [h for h in hs if len(h) >= 8]
            if hs:
                t, b = norm_title(hs[0]), "heading"
            else:
                t, b = first_sentence(clean_text(p["content"]["rendered"])), "first-sentence"
        else:
            b = "title"
        titles[p["id"]] = t
        basis[p["id"]] = b

    from collections import Counter
    counts = Counter(titles.values())
    dates_by_title: dict[str, list[str]] = {}
    for p in posts:
        dates_by_title.setdefault(titles[p["id"]], []).append(p["date"][:10])
    final: dict[int, str] = {}
    for p in posts:
        t = titles[p["id"]]
        if counts[t] > 1:
            # same headline on several posts: the date alone is not unique
            # (the site reposts articles a few hours apart), so fall back to
            # the minute when two posts share a day.
            days = dates_by_title[t]
            if len(set(days)) == len(days):
                t = f"{t} ({p['date'][:10]})"
            else:
                t = f"{t} ({p['date'][:10]} {p['date'][11:16]})"
        final[p["id"]] = t

    manifest, skipped = [], []
    built = 0
    for n, p in enumerate(posts, 1):
        if only and p["id"] not in only:
            continue
        text = clean_text(p["content"]["rendered"])
        if len(text) < 20:
            skipped.append({"id": p["id"], "link": p["link"],
                            "reason": "empty body", "chars": len(text)})
            continue
        fname = f"{p['id']}-{ascii_slug(p['slug'], 60)}.epub"
        path = os.path.join(EPUBS, fname)
        if os.path.exists(path) and not force:
            built += 1
            continue
        try:
            meta = build_epub(p, media, imap, final[p["id"]], path)
        except Exception as exc:  # noqa: BLE001
            skipped.append({"id": p["id"], "link": p["link"],
                            "reason": f"build error: {type(exc).__name__}: {exc}"[:160]})
            print(f"  FAIL {p['id']}: {type(exc).__name__}: {exc}", flush=True)
            continue
        manifest.append({
            "id": p["id"], "file": path, "slug": p["slug"],
            "link": p["link"], "title": meta["title"], "author": AUTHOR,
            "publisher": PUBLISHER, "date": meta["date"],
            "language": LANG, "description": meta["desc"],
            "categories": meta["categories"], "images": meta["images"],
            "images_missing": meta["images_missing"],
            "bytes": meta["bytes"], "title_basis": basis[p["id"]],
        })
        built += 1
        if n % 100 == 0:
            print(f"  {n}/{len(posts)} built={built}", flush=True)

    # merge with any earlier manifest rows so re-runs stay complete
    old = []
    if os.path.exists(MANIFEST):
        old = json.load(open(MANIFEST, encoding="utf-8"))
    by_id = {r["id"]: r for r in old}
    for r in manifest:
        by_id[r["id"]] = r
    rows = sorted(by_id.values(), key=lambda r: r["id"])
    json.dump(rows, open(MANIFEST, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(skipped, open(SKIP, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"manifest {len(rows)} rows; skipped {len(skipped)}")
    for s in skipped:
        print("  SKIP", s["id"], s["reason"], s["link"])


# ---------------------------------------------------------------- audit
def audit() -> int:
    from lxml import etree as ET
    rows = json.load(open(MANIFEST, encoding="utf-8"))
    bad = []
    for r in rows:
        p = r["file"]
        try:
            with zipfile.ZipFile(p) as z:
                names = z.namelist()
                infos = z.infolist()
                if infos[0].filename != "mimetype":
                    raise ValueError("mimetype not first")
                if infos[0].compress_type != zipfile.ZIP_STORED:
                    raise ValueError("mimetype compressed")
                if z.read("mimetype") != b"application/epub+zip":
                    raise ValueError("mimetype content")
                for n in ("META-INF/container.xml", "OEBPS/content.opf",
                          "OEBPS/nav.xhtml", "OEBPS/article.xhtml",
                          "OEBPS/titlepage.xhtml", "OEBPS/cover.xhtml",
                          "OEBPS/style.css"):
                    if n not in names:
                        raise ValueError(f"missing {n}")
                opf = ET.fromstring(z.read("OEBPS/content.opf"))
                ns = {"opf": "http://www.idpf.org/2007/opf",
                      "dc": "http://purl.org/dc/elements/1.1/"}
                md = opf.find("opf:metadata", ns)
                for f in ("title", "creator", "publisher", "date",
                          "language", "identifier", "description"):
                    if md.find(f"dc:{f}", ns) is None:
                        raise ValueError(f"missing dc:{f}")
                if md.find("dc:publisher", ns).text != PUBLISHER:
                    raise ValueError("publisher mismatch")
                if md.find("dc:creator", ns).text != AUTHOR:
                    raise ValueError("creator mismatch")
                # every manifest item exists; every xhtml parses
                for item in opf.find("opf:manifest", ns):
                    href = item.get("href")
                    if "OEBPS/" + href not in names:
                        raise ValueError(f"manifest item missing: {href}")
                    if href.endswith(".xhtml"):
                        ET.fromstring(z.read("OEBPS/" + href))
                # no remote asset references; every inline image is packaged
                for n in names:
                    if n.endswith((".xhtml", ".css")):
                        data = z.read(n).decode("utf-8", "replace")
                        for m in re.findall(r'(?:src|href)="(https?://[^"]+)"', data):
                            if "/images/" in m:
                                raise ValueError("remote image ref")
                art = z.read("OEBPS/article.xhtml").decode("utf-8", "replace")
                for src in re.findall(r'<img[^>]+src="([^"]+)"', art):
                    if "OEBPS/" + src.lstrip("./") not in names:
                        raise ValueError(f"inline image not packaged: {src}")
                if "OEBPS/cover.webp" not in names:
                    raise ValueError("no cover image")
        except Exception as exc:  # noqa: BLE001
            bad.append((r["id"], str(exc)[:120]))
    print(f"audited {len(rows)}: {len(rows)-len(bad)} ok, {len(bad)} bad")
    for i, e in bad[:20]:
        print("  BAD", i, e)
    sizes = [r["bytes"] for r in rows]
    print(f"size: median {sorted(sizes)[len(sizes)//2]/1024:.0f} KB, "
          f"total {sum(sizes)/1e6:.1f} MB")
    return 0 if not bad else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["media", "images", "build", "audit", "all"])
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    only = {int(x) for x in a.only.split(",") if x.strip()} or None
    if a.stage in ("media", "all"):
        stage_media()
    if a.stage in ("images", "all"):
        stage_images()
    if a.stage in ("build", "all"):
        stage_build(force=a.force, only=only)
    if a.stage in ("audit", "all"):
        return audit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
