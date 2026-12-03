from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

from src.api import mastodon_source
from src.api.bluesky_source import BlueskySource
from src.api.mastodon_source import InstanceRateLimit, MastodonSource, mastodon_instances
from src.api.research import MockResearch, clean_source_items
from src.api.research_http import ProviderHttpError


def test_bluesky_uses_app_password_and_keeps_only_requested_languages() -> None:
    calls = []
    english = "Delivery reliably arrives well before my lunch break."
    hindi = "खाना हमेशा समय पर आता है और स्वाद भी अच्छा है।"

    def post(key, text, lang):
        return {"uri": f"at://did:plc:demo/app.bsky.feed.post/{key}",
                "author": {"handle": "sample.bsky.social", "did": "did:plc:demo", "displayName": "Ignore"},
                "record": {"text": text, "langs": [lang]}}

    def request(url, headers, *, method="GET", body=None):
        parsed = urlsplit(url)
        assert parsed.hostname == "bsky.social"
        if parsed.path.endswith("createSession"):
            assert method == "POST" and body == {"identifier": "demo.bsky.social", "password": "app-password"}
            calls.append("login")
            return {"accessJwt": "test-token"}
        assert parsed.path.endswith("app.bsky.feed.searchPosts") and headers == {"Authorization": "Bearer test-token"}
        args = parse_qs(parsed.query)
        assert args["q"] == ["lunch service"]
        lang = args["lang"][0]
        calls.append(lang)
        if lang == "hi":
            return {"posts": [post("hindi", hindi, "hi-IN"), post("other", "Cette réponse est hors sujet.", "fr")]}
        return {"posts": [post("english", english, "en"), post("linkonly", "https://example.com #tag", "en")]}

    assert BlueskySource("", "app-password", request).fetch("lunch service") == []
    source = BlueskySource("demo.bsky.social", "app-password", request)
    comments = clean_source_items(source, "lunch service", set())
    assert [c.text for c in comments] == [english, hindi]
    assert all(c.author is None and c.video_url.startswith("https://bsky.app/profile/sample.bsky.social/post/")
               for c in comments)
    assert calls == ["login", "en", "hi"]


def test_mastodon_filters_and_stops_only_the_limited_instance(monkeypatch) -> None:
    now = 1_800_000_000.0
    monkeypatch.setattr(mastodon_source, "time", lambda: now)
    reset = datetime.fromtimestamp(now + 60, UTC).isoformat()
    assert mastodon_instances("") == ("mastodon.social",)
    assert mastodon_instances("mastodon.social, mas.to, third.example.org") == ("mastodon.social", "mas.to")
    calls = []

    def post(host, key, **fields):
        return {"url": f"https://{host}/@sample/{key}", "content": "<p>The lunch arrives before my break.</p>",
                "visibility": "public", "sensitive": False, "reblog": None} | fields

    def request(url):
        parsed = urlsplit(url)
        assert parsed.hostname
        calls.append((parsed.hostname, parsed.path))
        if parsed.hostname == "mastodon.social":
            return [post(parsed.hostname, 1), post(parsed.hostname, 2, sensitive=True),
                    post(parsed.hostname, 3, reblog={}), post(parsed.hostname, 4, visibility="private")], {
                "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": reset,
            }
        raise ProviderHttpError(429, None, headers={"Retry-After": "30"})

    source = MastodonSource("mastodon.social,mas.to", request, InstanceRateLimit())
    comments = clean_source_items(source, "lunch service", set())
    assert [c.video_url for c in comments] == ["https://mastodon.social/@sample/1"]
    assert comments[0].text == "The lunch arrives before my break."
    assert calls == [("mastodon.social", "/api/v1/timelines/tag/lunchservice"),
                     ("mas.to", "/api/v1/timelines/tag/lunchservice")]
    assert source.fetch("lunch service") == []
    now += 30
    source.fetch("lunch service")
    assert len(calls) == 3 and calls[-1][0] == "mas.to"


def test_keyless_mock_includes_both_social_fakes() -> None:
    first = MockResearch().index("tiffin")
    assert first == MockResearch().index("tiffin")
    assert {"bluesky", "mastodon"} <= {comment.source for comment in first}
