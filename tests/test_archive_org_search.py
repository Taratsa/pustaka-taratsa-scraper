from scrape_archipelago_aaa import _search


def test_uploader_search_can_filter_mediatype(monkeypatch):
    queries = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"response": {"docs": [], "numFound": 0}}

    def get(url, *, params, timeout):
        queries.append(params["q"])
        return Response()

    monkeypatch.setattr(_search.requests, "get", get)

    assert _search.get_all_identifiers_via_api(
        uploader_email="info@c2o-library.net", mediatype="texts"
    ) == []
    assert queries == ["uploader:info@c2o-library.net AND mediatype:texts"]
