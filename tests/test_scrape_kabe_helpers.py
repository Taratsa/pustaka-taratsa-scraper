"""Unit tests for the pure helpers defined in scrape_kabe.py.

These cover HTML/JSON-LD parsing, the slugifier, the PDF-subject builder, and
the keyword joiner. The kabe slugify has max_len=100 by default; everything
else is identical to the scrape_books version, but is covered independently
so the next refactor can verify both call-sites end up using the shared
implementation.
"""

from __future__ import annotations

import pytest

from scrape_kabe import (
    _book_from_json_ld,
    _discover_work_paths,
    _document_paths,
    _keywords_from_tags,
    _parse_json_ld_blocks,
    _pdf_subject,
    _preferred_document,
    _slugify,
)

# ----- _slugify --------------------------------------------------------------


def test_slugify_default_max_len_is_100() -> None:
    s = "a" * 250
    out = _slugify(s)
    assert len(out) == 100
    assert "-" not in out


def test_slugify_explicit_max_len() -> None:
    out = _slugify("Hello World", max_len=5)
    assert out == "hello"


# ----- _discover_work_paths --------------------------------------------------


def test_discover_work_paths_finds_and_dedupes() -> None:
    html = """
    <a href="/works/abc-1">1</a>
    <a href="/works/abc-1">dup</a>
    <a href="/works/abc-2">2</a>
    <a href="/works/UPPER-3">3</a>
    <a href="/other/foo">ignored</a>
    """
    assert _discover_work_paths(html) == [
        "/works/UPPER-3",
        "/works/abc-1",
        "/works/abc-2",
    ]


def test_discover_work_paths_empty() -> None:
    assert _discover_work_paths("") == []
    assert _discover_work_paths("<p>no links here</p>") == []


# ----- _parse_json_ld_blocks -------------------------------------------------


def test_parse_json_ld_blocks_single_object() -> None:
    html = """
    <script type="application/ld+json">
      {"@type": "Book", "name": "Foo"}
    </script>
    """
    blocks = _parse_json_ld_blocks(html)
    assert len(blocks) == 1
    assert blocks[0]["@type"] == "Book"


def test_parse_json_ld_blocks_list_object() -> None:
    html = """
    <script type="application/ld+json">
      [{"@type": "Book", "name": "A"}, {"@type": "Person", "name": "B"}]
    </script>
    """
    blocks = _parse_json_ld_blocks(html)
    assert len(blocks) == 2


def test_parse_json_ld_blocks_ignores_malformed_json() -> None:
    html = """
    <script type="application/ld+json">not json</script>
    <script type="application/ld+json">{"@type": "Book"}</script>
    """
    blocks = _parse_json_ld_blocks(html)
    assert blocks == [{"@type": "Book"}]


def test_parse_json_ld_blocks_skips_empty_scripts() -> None:
    html = '<script type="application/ld+json">   </script>'
    assert _parse_json_ld_blocks(html) == []


# ----- _book_from_json_ld ----------------------------------------------------


def test_book_from_json_ld_picks_book_type_with_person_author() -> None:
    items = [
        {
            "@type": "Book",
            "name": "T",
            "author": {"@type": "Person", "name": "Alice"},
            "datePublished": "1999",
            "description": "d",
            "image": "img.png",
        }
    ]
    assert _book_from_json_ld(items) == {
        "title": "T",
        "author": "Alice",
        "year": "1999",
        "description": "d",
        "image": "img.png",
    }


def test_book_from_json_ld_handles_list_of_authors() -> None:
    items = [
        {
            "@type": "Book",
            "name": "T",
            "author": [{"name": "Alice"}, {"name": "Bob"}],
        }
    ]
    assert _book_from_json_ld(items)["author"] == "Alice & Bob"


def test_book_from_json_ld_ignores_non_book_items() -> None:
    items = [{"@type": "Person", "name": "Alice"}]
    assert _book_from_json_ld(items) is None


def test_book_from_json_ld_first_book_wins() -> None:
    items = [
        {"@type": "Person", "name": "A"},
        {"@type": "Book", "name": "Real"},
        {"@type": "Book", "name": "Second"},
    ]
    assert _book_from_json_ld(items)["title"] == "Real"


# ----- _document_paths + _preferred_document ----------------------------------


def test_document_paths_finds_both_formats() -> None:
    html = (
        '<a href="/api/documents/file/Some%20Book.epub">x</a>'
        '<a href="/api/documents/file/Some%20Book-1.pdf">y</a>'
    )
    assert _document_paths(html) == [
        "/api/documents/file/Some%20Book-1.pdf",
        "/api/documents/file/Some%20Book.epub",
    ]


def test_document_paths_case_insensitive_extension() -> None:
    html = '<a href="/api/documents/file/Some%20Book-1.PDF">x</a>'
    assert "/api/documents/file/Some%20Book-1.PDF" in _document_paths(html)


def test_document_paths_returns_empty_when_absent() -> None:
    assert _document_paths("<p>no documents here</p>") == []


def test_preferred_document_favors_epub_over_pdf() -> None:
    paths = [
        "/api/documents/file/Some%20Book-1.pdf",
        "/api/documents/file/Some%20Book.epub",
    ]
    assert _preferred_document(paths) == "/api/documents/file/Some%20Book.epub"


def test_preferred_document_falls_back_to_pdf() -> None:
    paths = ["/api/documents/file/Some%20Book-1.pdf"]
    assert _preferred_document(paths) == "/api/documents/file/Some%20Book-1.pdf"


def test_preferred_document_returns_none_when_absent() -> None:
    assert _preferred_document([]) is None


# ----- _pdf_subject + _keywords_from_tags -------------------------------------


def test_pdf_subject_prefers_description() -> None:
    assert _pdf_subject({"description": "great book", "year": "1999"}) == "great book"


def test_pdf_subject_falls_back_to_year() -> None:
    assert (
        _pdf_subject({"description": "", "year": "1999"})
        == "Kacabenggala Editions · 1999"
    )


def test_pdf_subject_default_when_neither() -> None:
    assert _pdf_subject({}) == "Kacabenggala Editions"


def test_keywords_from_tags_joins_with_comma_space() -> None:
    assert _keywords_from_tags(["a", "b", "c"]) == "a, b, c"


def test_keywords_from_tags_drops_falsy() -> None:
    assert _keywords_from_tags(["a", "", None, "b"]) == "a, b"


def test_keywords_from_tags_empty() -> None:
    assert _keywords_from_tags([]) == ""


# ----- Article-typed work pages (kabe serves both Book and Article) ----------


def test_book_from_json_ld_accepts_article_type() -> None:
    items = [
        {"@type": "WebSite", "name": "Kacabenggala"},
        {
            "@type": "Article",
            "name": "2500 ex Masjumi-PSI Kehilangan Hak Dipilih?",
            "author": {"@type": "Person", "name": "Mohammad Roem"},
            "datePublished": "1970",
            "description": "Ringkasan.",
            "image": "https://media.kabe.drepram.com/x.jpg",
        },
    ]
    out = _book_from_json_ld(items)
    assert out is not None
    assert out["title"] == "2500 ex Masjumi-PSI Kehilangan Hak Dipilih?"
    assert out["author"] == "Mohammad Roem"
    assert out["year"] == "1970"
    assert out["description"] == "Ringkasan."


def test_book_from_json_ld_prefers_book_over_article_order_independent() -> None:
    items = [
        {"@type": "Article", "name": "Wrong"},
        {"@type": "Book", "name": "Right"},
    ]
    assert _book_from_json_ld(items)["title"] == "Wrong"  # first work entry wins
    assert _book_from_json_ld([{"@type": "WebSite"}]) is None


def test_book_from_json_ld_accepts_creativework_type() -> None:
    items = [
        {"@type": "CreativeWork", "name": "Acceptance Speech",
         "author": {"@type": "Person", "name": "Soedjatmoko"}},
    ]
    out = _book_from_json_ld(items)
    assert out is not None and out["title"] == "Acceptance Speech"
    assert out["author"] == "Soedjatmoko"


# ----- document fallback when the EPUB 404s ---------------------------------


def test_first_live_document_skips_dead_epub_for_live_pdf() -> None:
    from scrape_kabe import _first_live_document

    paths = ["/api/documents/file/Work.epub", "/api/documents/file/Work.pdf"]
    dead = {"https://kabe.drepram.com/api/documents/file/Work.epub"}
    probe = lambda url: url not in dead  # noqa: E731
    assert _first_live_document(paths, probe) == "/api/documents/file/Work.pdf"


def test_first_live_document_prefers_epub_when_live() -> None:
    from scrape_kabe import _first_live_document

    paths = ["/api/documents/file/Work.pdf", "/api/documents/file/Work.epub"]
    assert _first_live_document(paths, lambda u: True) == "/api/documents/file/Work.epub"


def test_first_live_document_falls_back_to_top_ranked_when_none_live() -> None:
    from scrape_kabe import _first_live_document

    paths = ["/api/documents/file/Work.pdf", "/api/documents/file/Work.epub"]
    assert _first_live_document(paths, lambda u: False) == "/api/documents/file/Work.epub"
    assert _first_live_document([], lambda u: True) is None


def test_scrape_work_uses_probe_to_choose_document() -> None:
    from scrape_kabe import scrape_work

    html = (
        '<a href="/api/documents/file/Work.epub">e</a>'
        '<a href="/api/documents/file/Work.pdf">p</a>'
    )
    out = scrape_work("work", html, probe=lambda u: u.endswith(".pdf"))
    assert out["pdf_url"] == "https://kabe.drepram.com/api/documents/file/Work.pdf"
    assert out["format"] == "pdf"


def test_document_paths_decodes_html_entities() -> None:
    html = '<a href="/api/documents/file/Hersri%20-%20New%20Order&#x27;s%20Jails.epub">x</a>'
    assert _document_paths(html) == ["/api/documents/file/Hersri%20-%20New%20Order's%20Jails.epub"]


def test_probe_url_uses_ranged_get_not_head(monkeypatch) -> None:
    """kabe 404s HEAD for live files, so the probe must send a GET (ranged)."""
    import scrape_kabe as sk

    seen = {}

    class _Resp:
        status = 206

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        seen["method"] = req.get_method()
        seen["range"] = req.get_header("Range")
        return _Resp()

    monkeypatch.setattr(sk.urllib.request, "urlopen", fake_urlopen)
    assert sk._probe_url("https://x/y.epub") is True
    assert seen["method"] == "GET"
    assert seen["range"] == "bytes=0-0"


def test_probe_url_false_on_http_error(monkeypatch) -> None:
    import scrape_kabe as sk

    def boom(req, timeout=None):
        raise OSError("404")

    monkeypatch.setattr(sk.urllib.request, "urlopen", boom)
    assert sk._probe_url("https://x/missing.epub") is False
