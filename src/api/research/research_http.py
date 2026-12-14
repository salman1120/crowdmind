import logging
import gzip
import json
import zlib
from collections.abc import Mapping
from typing import Protocol
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from src.api.research.evidence import ResearchUnavailable

from src.api.observability.telemetry import event


class RequestJson(Protocol):
    def __call__(
        self, url: str, headers: dict[str, str], *, method: str = "GET", body: object = None,
    ) -> dict: ...


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl) -> None:
        return None


class ProviderHttpError(ResearchUnavailable):
    def __init__(self, status: int, reason: str | None, backoff: object = None, headers: Mapping[str, str] | None = None) -> None:
        self.status = status
        self.reason = reason
        self.backoff = backoff
        self.headers = headers if headers is not None else {}


def read_json(raw: bytes, encoding: str = "") -> object:
    encoding = encoding.lower()
    if encoding == "gzip" or raw.startswith(b"\x1f\x8b"):
        raw = gzip.decompress(raw)
    elif encoding == "deflate":
        raw = zlib.decompress(raw)
    return json.loads(raw)


def request_json(
    url: str, headers: dict[str, str], *, method: str = "GET", body: object = None
) -> dict:
    result, _ = request_payload(url, headers, method=method, body=body)
    if not isinstance(result, dict):
        raise ResearchUnavailable()
    return result


def request_payload(
    url: str, headers: dict[str, str], *, method: str = "GET", body: object = None, allow_redirects: bool = True,
) -> tuple[object, Mapping[str, str]]:
    data = json.dumps(body).encode() if body is not None else None
    request = Request(
        url, data=data, headers={"Content-Type": "application/json", **headers}, method=method
    )
    opener = urlopen if allow_redirects else build_opener(NoRedirect()).open
    try:
        with opener(request, timeout=5) as response:
            response_headers = getattr(response, "headers", {})
            return read_json(response.read(), response_headers.get("Content-Encoding", "")), dict(response_headers.items())
    except HTTPError as exc:
        event(logging.WARNING, "research.http", "rejected", code="RESEARCH_HTTP_ERROR", http_status=exc.code, error=exc)
        reason = None
        backoff = None
        try:
            error = read_json(exc.read(), exc.headers.get("Content-Encoding", "") if exc.headers else "")
            if not isinstance(error, dict):
                raise ValueError
            backoff = error.get("backoff")
            details = error.get("error", {})
            if isinstance(details, str):
                reason = details
            elif isinstance(details, dict) and (reasons := details.get("errors")):
                reason = reasons[0].get("reason")
        except (AttributeError, ValueError, TypeError, IndexError, OSError, EOFError, zlib.error):
            pass
        finally:
            exc.close()
        raise ProviderHttpError(exc.code, reason, backoff, dict(exc.headers.items()) if exc.headers else {}) from None
    except (OSError, ValueError, EOFError, zlib.error) as exc:
        event(logging.WARNING, "research.http", "failed", code="RESEARCH_REQUEST_FAILED", error=exc)
        raise ResearchUnavailable() from exc


def request_private_json(
    url: str, headers: dict[str, str], *, method: str = "GET", body: object = None,
) -> dict:
    result, _ = request_payload(url, headers, method=method, body=body, allow_redirects=False)
    if not isinstance(result, dict):
        raise ResearchUnavailable()
    return result
