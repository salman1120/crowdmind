import gzip
from io import BytesIO
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from src.api.research.evidence import research_http
from src.api.research.evidence import stack_exchange_source
from src.api.research.evidence import clean_source_items
from src.api.research.stack_exchange_source import FakeStackExchangeSource, MethodBackoff, StackExchangeSource


def test_search_site_key_and_positive_posts() -> None:
    calls = []
    post = {"body": "<p>This local software works without a network connection.</p>",
            "score": 2, "owner": {"display_name": "R&amp;D"}, "content_license": "CC BY-SA 4.0"}

    def request(url: str, headers: dict, **_kwargs: object) -> dict:
        assert headers == {"Accept-Encoding": "gzip"}
        parsed = urlsplit(url)
        args = parse_qs(parsed.query)
        calls.append((parsed.path, args["site"][0]))
        assert args["filter"] == ["withbody"] and args["key"] == ["test-key"]
        if parsed.path.endswith("/search/advanced"):
            assert args["q"] == ["developer tools"]
            return {"items": [{**post, "question_id": 1}, {**post, "question_id": 2, "score": 0}]}
        assert parsed.path == "/2.3/questions/1;2/answers" and args["min"] == ["1"]
        return {"items": [{**post, "answer_id": 8, "body": "A local cache improves performance for offline work."},
                          {**post, "answer_id": 9, "score": -1}]}

    source = StackExchangeSource("test-key", request, MethodBackoff())
    comments = clean_source_items(source, "developer tools", set())
    assert [c.video_url for c in comments] == ["https://stackoverflow.com/q/1", "https://stackoverflow.com/a/8"]
    assert comments[0].author == "R&D" and comments[0].license_name == "CC BY-SA 4.0"
    assert comments[0].text.startswith("This local software")
    assert calls == [("/2.3/search/advanced", "stackoverflow"), ("/2.3/questions/1;2/answers", "stackoverflow")]
    assert source.fetch("fountain pens") == []


def test_shared_backoff_across_categories_and_answer_ids(monkeypatch) -> None:
    now = 100.0
    monkeypatch.setattr(stack_exchange_source, "monotonic", lambda: now)
    calls = []

    def request(url: str, headers: dict, **_kwargs: object) -> dict:
        parsed = urlsplit(url)
        args = parse_qs(parsed.query)
        assert "key" not in args
        calls.append(parsed.path)
        if parsed.path.endswith("/search/advanced"):
            site = args["site"][0]
            return {"backoff": 5, "items": [{"question_id": 1 if site == "fitness" else 2, "score": 1,
                                            "body": "I use these tools for my daily training."}]}
        return {"items": [], "backoff": 20}

    throttle = MethodBackoff()
    first = StackExchangeSource(request=request, backoff=throttle)
    second = StackExchangeSource(request=request, backoff=throttle)
    assert first.fetch("fitness program")[0].url.startswith("https://fitness.stackexchange.com/")
    assert second.fetch("cooking hardware") == []
    now += 5
    assert second.fetch("cooking hardware")[0].url == "https://cooking.stackexchange.com/q/2"
    assert calls == ["/2.3/search/advanced", "/2.3/questions/1/answers", "/2.3/search/advanced"]


def test_gzip_http_error_backoff_survives_next_run(monkeypatch) -> None:
    calls = 0

    def response(request, timeout):
        nonlocal calls
        calls += 1
        raise HTTPError(request.full_url, 502, "Throttled", {},
                        BytesIO(gzip.compress(b'{"backoff":30,"error_name":"throttle_violation"}')))

    monkeypatch.setattr(research_http, "urlopen", response)
    throttle = MethodBackoff()
    source = StackExchangeSource(backoff=throttle)
    try:
        source.fetch("developer tools")
    except research_http.ProviderHttpError as exc:
        assert exc.backoff == 30
    else:
        raise AssertionError("Expected the first API call to fail")
    assert source.fetch("developer tools") == [] and calls == 1
    fake = FakeStackExchangeSource()
    assert fake.fetch("category") == fake.fetch("category")
