from urllib.parse import parse_qs, urlsplit

from src.api.research.app_store_source import AppStoreSource, FakeAppStoreSource
from src.api.research.evidence import clean_source_items
from src.api.research.research_http import ProviderHttpError
from src.api.schemas.product import CustomerDraft
from src.api.simulation.persona_evidence import bind_citation


def test_indian_search_recent_reviews_and_citation() -> None:
    calls = []
    review = {
        "title": {"label": "Helpful +91 98765 43210"},
        "content": {"label": "<p>Consistent deliveries make the app useful. Write contact@example.com.</p>" * 10},
        "im:rating": {"label": "4"}, "updated": {"label": "2026-12-01T10:30:00+05:30"},
        "author": {"name": {"label": "private_author"}},
    }

    def request(url: str, headers: dict, **_kwargs: object) -> dict:
        assert headers == {}
        target = urlsplit(url)
        assert target.hostname == "itunes.apple.com"
        calls.append(target.path)
        if target.path == "/search":
            assert parse_qs(target.query) == {
                "term": ["meal delivery"], "country": ["in"], "entity": ["software"], "limit": ["3"],
            }
            return {"results": [{"trackId": i} for i in (1, 1, 2, 3, 4)]}
        if "/id=1/" in target.path:
            raise ProviderHttpError(404, None)
        if "/id=2/" in target.path:
            return {"feed": {"entry": review}}
        return {"feed": {"entry": [{"title": {"label": "App metadata"}},
                                   {**review, "content": {"label": ""}}, review]}}

    comments = clean_source_items(AppStoreSource(request), "meal delivery", set())
    assert calls == ["/search", *[f"/in/rss/customerreviews/page=1/id={i}/sortby=mostrecent/json" for i in (1, 2, 3)]]
    assert len(comments) == 1
    comment = comments[0]
    assert comment.source == "app_store" and comment.text.startswith("Helpful [phone removed] — Consistent")
    assert len(comment.text.encode()) <= 240
    assert "contact@example.com" not in comment.text and "private_author" not in comment.text
    customer = bind_citation(CustomerDraft(name="A", decision="BUY", reason="Reliable delivery"), comment)
    assert customer.citation is not None
    assert customer.citation.quote == comment.text and customer.citation.rating == 4
    assert customer.citation.date == "2026-12-01"
    assert customer.citation.video_url == "https://apps.apple.com/in/app/id2"


def test_no_matches_skips_feeds_and_mock_source_is_repeatable() -> None:
    def empty(url: str, headers: dict, **_kwargs: object) -> dict:
        assert urlsplit(url).path == "/search"
        return {"results": []}

    assert AppStoreSource(empty).fetch("no app") == []
    fake = FakeAppStoreSource()
    assert fake.fetch("meal delivery") == fake.fetch("meal delivery")
    assert clean_source_items(fake, "meal delivery", set())[0].rating == 4
