"""Focused tests for the SEA Anarchist Library scraper.

Pure-parsing tests: no network. Fixtures mirror AMuseWiki's two listing
layouts and the detail-page preamble.
"""

from __future__ import annotations

from scrape_sea_anarchist_library import (
    _extract_entries,
    _extract_preamble,
    _iso_pubdate,
    _strip_tags,
    _ListingParser,
)


# Compact layout: the main <a> carries class="list-group-item".
COMPACT_HTML = """
<div class="amw-post-inner-listing">
<div class="list-group">
  <div class="amw-listing-item">
    <a href="https://sea.theanarchistlibrary.org/library/sadra-absennya-id"
       class="list-group-item clearfix">
      <strong>Absennya Teori</strong> — L. Sadra
      <span class="pull-right clearfix amw-list-text-pubdate-locale">
        <small>Oct 24, 2022</small>
      </span>
    </a>
  </div>
  <div class="amw-listing-item">
    <a href="https://sea.theanarchistlibrary.org/library/kropotkin-ideal-id"
       class="list-group-item clearfix">
      <strong>Anarkis yang Ideal</strong> — Peter Kropotkin
      <span class="pull-right clearfix amw-list-text-pubdate-locale">
        <small>Jan 8, 2021</small>
      </span>
    </a>
  </div>
</div>
</div>
"""

# Cover layout: class="list-group-item" sits on the wrapping <div>, the
# anchors are bare, and the pubdate is a <small> carrying the class.
COVER_HTML = """
<div class="amw-post-inner-listing">
  <div class="amw-listing-item">
    <div class="list-group-item clearfix">
      <div class="text-cover-img-mini-container">
        <a href="https://sea.theanarchistlibrary.org/library/tim-katalis-anarki-id">
          <img src="https://sea.theanarchistlibrary.org/uploads/thumb.jpg" />
        </a>
      </div>
      <div>
        <h2 class="amw-latest-listing-item-title h3">
          <small>Tim Katalis</small><br />
          <a href="https://sea.theanarchistlibrary.org/library/tim-katalis-anarki-id">Anarki Jauh dari Kematian!</a>
        </h2>
      </div>
      <div class="amw-latest-listing-item-date">
        <small class="amw-list-text-pubdate-locale">Jan 8, 2021</small>
        <span class="amw-read-more-link pull-right">
          <a href="https://sea.theanarchistlibrary.org/library/tim-katalis-anarki-id">Read the ...</a>
        </span>
      </div>
    </div>
  </div>
</div>
"""

DETAIL_HTML = """
<div id="preamble">
  <div id="texttitle">
    <span id="texttitle-label"><strong>Title:</strong></span>
    Why Not To Trust Your School
  </div>
  <div id="authors">
    <span id="authors-label"><strong>Author:</strong></span>
    <a href="/category/author/anonymous" class="text-authors-item">anonymous</a>
  </div>
  <div id="topics">
    <span id="topics-label"><strong>Topics:</strong></span>
    <a href="/category/topic/education" class="text-topics-item">education</a>,
    <a href="/category/topic/pendidikan" class="text-topics-item">pendidikan</a>
  </div>
  <div id="languages">
    <span id="languages-label"><strong>Language:</strong></span>
    <a href="/category/language/bahasa-indonesia" class="text-languages-item">Bahasa Indonesia</a>
  </div>
  <div id="publications">
    <span id="publications-label"><strong>Publication:</strong></span>
    <a href="/category/publication/east-priangan-student-union"
       class="text-publications-item">East Priangan Student Union</a>
  </div>
  <div id="preamblenotes">
    <span id="preamblenotes-label"><strong>Notes:</strong></span>
    Diterjemahkan secara bebas oleh <strong>Tim E.P.S.U.</strong> dari
    “<a class="text-amuse-link" href="https://theanarchistlibrary.org/library/orig">Why Not To Trust Your School</a>.”
  </div>
</div>
<h1 id="text-title">Why Not To Trust Your School</h1>
<h3 id="text-author">anonymous</h3>
"""


def test_compact_layout_entries_and_pubdates() -> None:
    entries = _extract_entries(COMPACT_HTML)
    assert [url.rsplit("/", 1)[-1] for url, _ in entries] == [
        "sadra-absennya-id",
        "kropotkin-ideal-id",
    ]
    assert [iso for _, iso in entries] == ["2022-10-24", "2021-01-08"]


def test_cover_layout_entries_not_dropped() -> None:
    """Entries whose anchor lacks the list-group-item class must survive."""
    entries = _extract_entries(COVER_HTML)
    assert [url.rsplit("/", 1)[-1] for url, _ in entries] == ["tim-katalis-anarki-id"]
    assert entries[0][1] == "2021-01-08"


def test_cover_layout_takes_first_anchor_not_read_more() -> None:
    parser = _ListingParser()
    parser.feed(COVER_HTML)
    assert parser.entries == [
        "https://sea.theanarchistlibrary.org/library/tim-katalis-anarki-id"
    ]


def test_iso_pubdate_parses_and_degrades() -> None:
    assert _iso_pubdate("Oct 24, 2022") == "2022-10-24"
    assert _iso_pubdate("Jan 8, 2021") == "2021-01-08"
    assert _iso_pubdate("Dec 1, 2019") == "2019-12-01"
    # Unrecognized shapes degrade to "" rather than raising.
    assert _iso_pubdate("") == ""
    assert _iso_pubdate("n.d.") == ""
    assert _iso_pubdate("24 Oktober 2022") == ""


def test_preamble_publication_is_publisher() -> None:
    fields = _extract_preamble(DETAIL_HTML)
    assert fields["publication"] == "East Priangan Student Union"
    assert fields["title"] == "Why Not To Trust Your School"
    assert fields["authors"] == "anonymous"
    assert fields["language"] == "Bahasa Indonesia"
    assert fields["topics"] == "education, pendidikan"


def test_preamble_notes_keep_prose_not_just_anchor() -> None:
    """Notes is free prose: inline tags are stripped, the anchor text stays
    in place rather than replacing the whole block."""
    fields = _extract_preamble(DETAIL_HTML)
    notes = fields["notes"]
    assert notes.startswith("Diterjemahkan secara bebas oleh Tim E.P.S.U. dari")
    assert "Why Not To Trust Your School" in notes
    # Inline tags must not leave stray spaces around punctuation.
    assert "“ Why" not in notes
    assert "<" not in notes


def test_preamble_missing_blocks_are_empty_strings() -> None:
    fields = _extract_preamble("<div id='nothing'>hi</div>")
    for key in ("title", "authors", "topics", "language", "publication", "notes"):
        assert fields[key] == ""


def test_strip_tags_inline_vs_block() -> None:
    # Inline tags vanish without leaving a space.
    assert _strip_tags('dari “<a href="x">Why Not</a>.”') == "dari “Why Not.”"
    assert _strip_tags("<strong>Tim E.P.S.U.</strong>") == "Tim E.P.S.U."
    # Block tags keep a separating space so text doesn't concatenate.
    assert _strip_tags("a<p>b</p>c") == "a b c"
