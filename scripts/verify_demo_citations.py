"""Check a recorded live demo against the original public sources and local fixtures."""

import argparse
import json
import os
import re
from pathlib import Path
from time import sleep
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx
from dotenv import dotenv_values

from src.api.research.app_store_source import AppStoreSource
from src.api.research.evidence import MAX_REVIEW_BYTES, ResearchUnavailable, clean_comment, clean_text
from src.api.research.extra_review_sources import PlayStoreSource
from src.api.research.mastodon_source import mastodon_instances
from src.api.research.research_http import request_private_json
from src.api.research.stack_exchange_source import SITES
from src.api.storage.report_exports import source_url
from src.api.schemas.product import Citation

DATA = Path("src/web/data/demo-runs.json")
ENV = Path("src/api/.env")
STACK_SITES = {host: site for site, host, _ in SITES}
# Keep these patterns within the same URL shapes as CitationQuote in the web app.
URLS = {
    "youtube": r"https://www\.youtube\.com/watch\?v=([A-Za-z0-9_-]{11})",
    "hacker_news": r"https://news\.ycombinator\.com/item\?id=([1-9][0-9]{0,15})",
    "stack_exchange": r"https://([a-z.]+)/([qa])/([1-9][0-9]{0,15})",
    "app_store": r"https://apps\.apple\.com/in/app/id([1-9][0-9]{0,15})",
    "play_store": r"https://play\.google\.com/store/apps/details\?id=([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)",
    "bluesky": r"https://bsky\.app/profile/([a-z0-9-]+(?:\.[a-z0-9-]+)+)/post/([A-Za-z0-9_-]{1,64})",
    "mastodon": r"https://([a-z0-9-]+(?:\.[a-z0-9-]+)+)/(?:@[A-Za-z0-9_.-]+/|users/[A-Za-z0-9_.-]+/statuses/)(\d{1,30})",
}
PLACEHOLDER = re.compile(r"demo0+\d|example\.demo|item\?id=100[1-5]$|(?:^|\.)example\.(?:org|com|test)(?:/|$)", re.I)
YOUTUBE = "https://www.googleapis.com/youtube/v3"
STACK = "https://api.stackexchange.com/2.3"


class VerificationError(Exception):
    """A URL or excerpt could not be tied to the upstream evidence."""


def media_id(source: str, url: str) -> tuple[str, ...]:
    """Validate an original public citation and extract its provider identifiers."""
    if PLACEHOLDER.search(url) or not source_url(Citation(source=source, video_url=url, quote=None)):
        raise VerificationError("placeholder or unapproved URL")
    match = re.fullmatch(URLS.get(source, r"(?!)"), url)
    if not match:
        raise VerificationError("URL does not match the app's canonical source shape")
    if source == "stack_exchange" and match[1] not in STACK_SITES:
        raise VerificationError("unsupported Stack Exchange site")
    if source == "mastodon" and match[1] not in mastodon_instances(os.getenv("MASTODON_INSTANCES", "")):
        raise VerificationError("unconfigured Mastodon instance")
    return match.groups()


def canonical_page(source: str, original: str, identifiers: tuple[str, ...], target: str) -> bool:
    """Accept redirects only when their destination still identifies the same resource."""
    if target == original:
        return True
    parsed = urlsplit(target)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port:
        return False
    if source == "youtube":
        return (parsed.hostname == "www.youtube.com" and parsed.path == "/watch"
                and parse_qs(parsed.query).get("v") == [identifiers[0]])
    if source == "stack_exchange":
        host, kind, post_id = identifiers
        if parsed.hostname != host:
            return False
        question = re.fullmatch(r"/questions/(\d+)(?:/[^/]+)?/?", parsed.path)
        return bool(question and (question[1] == post_id if kind == "q" else parsed.fragment == post_id))
    if source == "app_store":
        return parsed.hostname == "apps.apple.com" and bool(
            re.fullmatch(rf"/in/app/(?:[^/]+/)?id{identifiers[0]}/?", parsed.path)
        )
    if source == "play_store":
        return parsed.hostname == "play.google.com" and parsed.path == "/store/apps/details" and bool(
            re.search(rf"(?:^|&)id={re.escape(identifiers[0])}(?:&|$)", parsed.query)
        )
    return False


class CitationVerifier:
    """Read public source pages and independently retrieve the source text via provider APIs."""

    def __init__(self, client: httpx.Client, settings: dict[str, str | None]) -> None:
        self.client = client
        self.settings = settings
        self.texts: dict[str, list[str]] = {}

    def json(self, url: str, headers: dict[str, str] | None = None, **params: str | int) -> dict:
        response = self.client.get(url, params=params, headers=headers)
        if response.status_code != 200:
            raise VerificationError(f"source API returned HTTP {response.status_code}")
        data = response.json()
        if not isinstance(data, dict):
            raise VerificationError("unexpected source API response")
        return data

    def page(self, source: str, url: str, identifiers: tuple[str, ...]) -> None:
        target = url
        for attempt in range(5):
            response = self.client.get(target)
            if response.status_code == 200:
                return
            if response.is_redirect and "location" in response.headers:
                redirected = urljoin(target, response.headers["location"])
                if canonical_page(source, url, identifiers, redirected):
                    target = redirected
                    continue
                # Retry the original public URL when YouTube presents an intermediary.
                # The intermediary itself never satisfies citation verification.
                route = urlsplit(redirected)
                if source != "youtube" or not (
                    route.hostname == "consent.youtube.com"
                    or route.hostname in {"www.google.com", "www.youtube.com"} and route.path.startswith("/sorry")
                ):
                    raise VerificationError("public page redirected away from the cited source")
            elif response.status_code not in {429, 502, 503, 504}:
                raise VerificationError(f"public page returned HTTP {response.status_code}")
            if attempt < 4:
                sleep(attempt + 1)
                target = url
        raise VerificationError("public page did not resolve to the cited source")

    def youtube(self, video: str) -> list[str]:
        key = self.settings.get("YOUTUBE_API_KEY")
        if not key:
            raise VerificationError("missing YouTube API key")
        headers = {"X-Goog-Api-Key": key}
        metadata = self.json(f"{YOUTUBE}/videos", headers, part="id", id=video)
        if not any(item.get("id") == video for item in metadata.get("items", [])):
            raise VerificationError("video is unavailable")
        results = []
        params: dict[str, str | int] = {
            "part": "snippet", "videoId": video, "order": "relevance", "maxResults": 100, "textFormat": "plainText",
        }
        for _ in range(3):
            page = self.json(f"{YOUTUBE}/commentThreads", headers, **params)
            for item in page.get("items", []):
                snippet = item.get("snippet", {}).get("topLevelComment", {}).get("snippet", {})
                if snippet.get("videoId") == video:
                    results.append(snippet.get("textOriginal") or snippet.get("textDisplay") or "")
            if not (token := page.get("nextPageToken")):
                break
            params["pageToken"] = token
        return results

    def upstream(self, source: str, ids: tuple[str, ...]) -> list[str]:
        if source == "youtube":
            return self.youtube(ids[0])
        if source == "hacker_news":
            item = self.json(f"https://hacker-news.firebaseio.com/v0/item/{ids[0]}.json")
            if str(item.get("id")) == ids[0] and not (item.get("deleted") or item.get("dead")):
                return [item.get("text") or ""]
            return []
        if source == "stack_exchange":
            host, kind, post_id = ids
            endpoint, field = ("questions", "question_id") if kind == "q" else ("answers", "answer_id")
            args = {"site": STACK_SITES[host], "filter": "withbody"}
            if key := self.settings.get("STACKEXCHANGE_KEY"):
                args["key"] = key
            body = self.json(f"{STACK}/{endpoint}/{post_id}", **args)
            return [item.get("body") or "" for item in body.get("items", []) if str(item.get(field)) == post_id]
        if source == "app_store":
            rows = AppStoreSource().reviews(int(ids[0]))
            return [f"{clean_text(row.title).encode()[:72].decode(errors='ignore').rstrip()} — {clean_comment(row.text, max_bytes=MAX_REVIEW_BYTES)}"
                    if row.title else row.text for row in rows]
        if source == "play_store":
            token = self.settings.get("PLAY_STORE_ACCESS_TOKEN")
            if not token:
                raise VerificationError("Play Store review verification requires publisher access")
            return [item.text for item in PlayStoreSource(ids[0], token, request_private_json).fetch("")]
        if source == "bluesky":
            host = "https://public.api.bsky.app/xrpc"
            identity = self.json(f"{host}/com.atproto.identity.resolveHandle", handle=ids[0])
            uri = f"at://{identity['did']}/app.bsky.feed.post/{ids[1]}"
            posts = self.json(f"{host}/app.bsky.feed.getPosts", uris=uri)
            return [post.get("record", {}).get("text") or "" for post in posts.get("posts", []) if post.get("uri") == uri]
        host, status_id = ids
        item = self.json(f"https://{host}/api/v1/statuses/{status_id}")
        return [item.get("content") or ""] if item.get("id") == status_id else []

    def verify(self, citation: dict) -> None:
        """Prove the submitted excerpt still occurs at its cited public source."""
        source, url = citation["source"], citation["video_url"]
        ids = media_id(source, url)
        if url not in self.texts:
            self.page(source, url, ids)
            self.texts[url] = self.upstream(source, ids)
        quote = citation["quote"]
        if not any(quote in text or quote in clean_comment(text, max_bytes=MAX_REVIEW_BYTES)
                   for text in self.texts[url] if isinstance(text, str)):
            raise VerificationError("recorded excerpt was not found in the upstream source")


def verify_run(recording: dict, verifier: CitationVerifier | None) -> list[str]:
    """Check each persona and private CSV excerpt without logging either text or URLs."""
    errors = []
    for index, persona in enumerate((recording.get("result") or {}).get("customers", []), 1):
        try:
            citation = persona.get("citation")
            if not citation or not str(citation.get("quote") or "").strip() or citation.get("is_fixture"):
                raise VerificationError("no live source excerpt")
            if not persona.get("evidence_ref"):
                raise VerificationError("missing persona evidence reference")
            if citation.get("source") == "founder":
                from src.api.schemas.founder import FounderCSV

                if citation.get("video_url"):
                    raise VerificationError("private CSV evidence has a public URL")
                rows = FounderCSV.model_validate(recording.get("file")).comments()
                if not any(row.ref == persona["evidence_ref"] and row.text == citation["quote"] for row in rows):
                    raise VerificationError("excerpt does not match the assigned CSV response")
            else:
                media_id(citation.get("source") or "", citation.get("video_url") or "")
                if verifier is not None:
                    verifier.verify(citation)
        except VerificationError as exc:
            errors.append(f"persona {index}: {exc}")
        except (ValueError, KeyError, TypeError, OSError, ResearchUnavailable, httpx.HTTPError):
            errors.append(f"persona {index}: invalid or unavailable source response")
    if revised := recording.get("revised"):
        errors.extend(f"revised offer {error}" for error in verify_run(revised, verifier))
    return errors


def main() -> None:
    """Revalidate every public link and excerpt in the frozen demo."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=DATA)
    parser.add_argument("--offline", action="store_true", help="Check citation shape without contacting source providers.")
    args = parser.parse_args()
    settings = dotenv_values(ENV, interpolate=False)
    with httpx.Client(timeout=12, headers={"User-Agent": "Mozilla/5.0"}) as client:
        verifier = None if args.offline else CitationVerifier(client, settings)
        recordings = json.loads(args.path.read_text())
        if "result" in recordings:
            recordings = {"recording": recordings}
        issues = [f"{key} · {error}" for key, run in recordings.items() for error in verify_run(run, verifier)]
    for issue in issues:
        print(issue)
    if issues:
        raise SystemExit(1)
    print(f"Verified {len(recordings)} recordings{' offline' if args.offline else ' against their sources'}.")


if __name__ == "__main__":
    main()
