from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from src.api.research.evidence import research_providers
from src.api.storage import cleanup
from src.api.research.hacker_news_source import FakeHackerNewsSource, HackerNewsSource
from src.api.research.evidence import MockResearch, clean_source_items
from src.api.schemas.product import IdeaInput
from src.api.simulation.simulation_graph import mock_chat, run_simulation


def test_search_uses_story_and_category_comments_then_redacts_and_deduplicates() -> None:
    requests = []
    common = {"objectID": "10", "created_at": "2026-12-01T15:09:21Z",
              "comment_text": "<p>Review about meal subscriptions. Email contact@example.com.</p>"}

    def request(url: str, headers: dict, **_kwargs: object) -> dict:
        assert not headers
        args = parse_qs(urlsplit(url).query)
        requests.append(args["tags"][0])
        if args["tags"] == ["story"]:
            assert args["query"] == ["meal subscriptions"]
            return {"hits": [{"objectID": "8", "story_text": "This is story text, not a comment."}]}
        if args["tags"] == ["comment"]:
            assert args["query"] == ["meal subscriptions"]
            return {"hits": [common, {"objectID": "11", "comment_text": "<p> </p>"},
                             {"objectID": "evil", "comment_text": "This does not have a valid item ID."}]}
        assert args["tags"] == ["comment,(story_8)"]
        return {"hits": [common, {**common, "objectID": "12"},
                         {"objectID": "13", "comment_text": "An actual subscription cost review. " * 20}]}

    comments = clean_source_items(HackerNewsSource(request), "meal subscriptions", set())
    assert requests == ["story", "comment", "comment,(story_8)"]
    assert [c.video_url.rsplit("=", 1)[1] for c in comments] == ["10", "13"]
    assert comments[0].date == "2026-12-01"
    assert "[email removed]" in comments[0].text and "contact@example.com" not in comments[0].text
    assert len(comments[1].text) <= 300


def test_mock_cites_hacker_news_deterministically() -> None:
    idea = IdeaInput(name="Lunchbox", description="Weekday meals", target_customer="Office workers", price_inr="900")
    index = MockResearch()
    comments = index.index("tiffin and home food delivery")
    assert comments[-1].source == "hacker_news" and comments[-1].is_fixture
    result = run_simulation(idea, mock_chat(idea))
    assert result == run_simulation(idea, mock_chat(idea))
    assert any(c.citation and c.citation.source == "hacker_news" for c in result.customers)


def test_hn_vectors_use_the_shared_cleanup_filter(monkeypatch) -> None:
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "fake")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "fake")
    monkeypatch.setenv("QDRANT_URL", "https://qdrant.example.test")
    monkeypatch.setenv("QDRANT_API_KEY", "fake")
    monkeypatch.setattr(research_providers, "prepare_collection", lambda *_: None)
    research = research_providers.LiveResearch(uuid4(), sources=(FakeHackerNewsSource(),))
    monkeypatch.setattr(research, "embed", lambda texts: [[1.0] * 384 for _ in texts])
    points = []
    monkeypatch.setattr(research, "qdrant", lambda path, method, body: points.extend(body["points"]))
    research.category = "subscriptions"
    batch = research.refresh()
    assert len(points) == 1
    point = points[0]["payload"]
    assert point["source"] == "hacker_news" and point["date"] == "2026-01-01"
    assert point["url"] == batch.comments[0].video_url and point["category"] == "subscriptions"

    def delete(url, headers, *, method, body):
        assert url.endswith("/points/delete?wait=true")
        assert method == "POST"
        age_filter = body["filter"]["should"][0]
        assert age_filter == {"key": "created_at", "range": {"lt": point["created_at"] + 1}}
        return {"result": {"status": "completed"}}

    monkeypatch.setattr(cleanup, "request_json", delete)
    cleanup.cleanup_vectors(point["created_at"] + 1, point["created_at"] + 86401)
