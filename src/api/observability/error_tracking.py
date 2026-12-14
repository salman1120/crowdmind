"""Explicit error and performance reporting with a narrow outbound allowlist."""

import logging
import os
import re
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from subprocess import DEVNULL, SubprocessError, check_output
from typing import Iterator, Literal
from uuid import UUID

import sentry_sdk
from fastapi import Request
from fastapi.routing import APIRoute
from sentry_sdk.traces import Span
from sentry_sdk.types import Attributes, Event, Hint, SpanJSON

from src.api.observability.telemetry import event as log_event

ERROR_CODES = frozenset({
    "STARTUP_FAILED", "INTERNAL_ERROR", "STORAGE_UNAVAILABLE", "PROVIDER_UNAVAILABLE",
    "RUN_INTERRUPTED", "RUN_TIMEOUT", "MODEL_OUTPUT_INVALID", "CITATION_INVALID",
    "RETENTION_CLEANUP_FAILED", "BACKGROUND_TASK_FAILED", "RUN_STREAM_FAILED", "RETRIEVAL_UNAVAILABLE",
})
PERFORMANCE_SPANS = frozenset({"api.request", "api.simulation"})
COMMIT = re.compile(r"[a-f0-9]{40}")
RUN_ID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", re.IGNORECASE)
API_ROOT = Path(__file__).resolve().parents[1]
SOURCE = re.compile(r"(?:(?:src/)?api/)?((?:[a-z_]+/)?[a-z_][a-z_0-9]*\.py)")
API_FILES = frozenset(path.relative_to(API_ROOT).as_posix() for path in API_ROOT.rglob("*.py"))
IDENTIFIER = r"[a-zA-Z_][a-zA-Z_0-9]*"
EXCEPTION_NAME = re.compile(rf"{IDENTIFIER}(?:\.{IDENTIFIER})*")
FUNCTION_NAME = re.compile(rf"{IDENTIFIER}(?:\.{IDENTIFIER})*|<(?:module|lambda|listcomp|dictcomp|setcomp|genexpr)>")
ROUTE_SEGMENT = rf"(?:[a-zA-Z0-9_-]+|\{{{IDENTIFIER}\}})"
ROUTE_TEMPLATE = re.compile(rf"/(?:{ROUTE_SEGMENT}(?:/{ROUTE_SEGMENT})*/?)?")
HTTP_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"})


@dataclass(frozen=True)
class ErrorRoute:
    """Allowlisted HTTP method and route template for error reporting."""
    method: str
    template: str


def matched_route(request: Request) -> ErrorRoute | None:
    """Return the matched route template and method, or None if unavailable."""
    route = request.scope.get("route")
    if isinstance(route, APIRoute) and route.methods and request.method in route.methods:
        return ErrorRoute(request.method, route.path_format)
    return None


def safe_release(value: object) -> str:
    """Return an allowlisted commit SHA, or an empty string."""
    return value if isinstance(value, str) and COMMIT.fullmatch(value) else ""


def release_sha() -> str:
    """Resolve the release from deployment configuration or the local Git checkout."""
    release = safe_release(os.getenv("SENTRY_RELEASE") or os.getenv("RENDER_GIT_COMMIT"))
    if release:
        return release
    with suppress(OSError, SubprocessError, UnicodeError):
        return safe_release(check_output(
            ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[3],
            text=True, timeout=1, stderr=DEVNULL,
        ).strip())
    return ""


def safe_run_id(value: object) -> str | None:
    """Return a valid UUID string, or None."""
    return value if isinstance(value, str) and RUN_ID.fullmatch(value) else None


def scrub_error(event: Event, _hint: Hint) -> Event | None:
    """Project an error envelope onto the safe fields and drop unsupported events."""
    tags = event.get("tags") or {}
    code = tags.get("error_code")
    if not isinstance(code, str) or code not in ERROR_CODES:
        return None
    release = safe_release(event.get("release"))
    public_tags = {"error_code": code, **({"release": release} if release else {})}
    method, route = tags.get("http.method"), tags.get("http.route")
    if (isinstance(method, str) and method in HTTP_METHODS
            and isinstance(route, str) and ROUTE_TEMPLATE.fullmatch(route)):
        public_tags.update({"http.method": method, "http.route": route})
    run_id = safe_run_id(tags.get("run_id"))
    if run_id:
        public_tags["run_id"] = run_id
    cleaned: Event = {
        "event_id": event["event_id"], "timestamp": event["timestamp"], "level": "error",
        "platform": "python", "message": code, "tags": public_tags, "fingerprint": [code],
    }
    if release:
        cleaned["release"] = release
    if "http.route" in public_tags:
        cleaned["transaction"] = f"{public_tags['http.method']} {public_tags['http.route']}"
        cleaned["transaction_info"] = {"source": "route"}
    exceptions = []
    for error in (event.get("exception") or {}).get("values", []):
        name, module = error.get("type"), error.get("module")
        if not isinstance(name, str) or not EXCEPTION_NAME.fullmatch(name):
            continue
        if isinstance(module, str) and module != "builtins" and EXCEPTION_NAME.fullmatch(module) and "." not in name:
            name = f"{module}.{name}"
        frames = []
        for frame in (error.get("stacktrace") or {}).get("frames", []):
            filename, line = frame.get("filename"), frame.get("lineno")
            path = frame.get("abs_path") or filename
            if isinstance(path, str) and Path(path).is_absolute():
                source = Path(path).resolve()
                if not source.is_relative_to(API_ROOT):
                    continue
                filename = source.relative_to(API_ROOT).as_posix()
            match = SOURCE.fullmatch(filename) if isinstance(filename, str) else None
            if not match or match[1] not in API_FILES or type(line) is not int or line < 1:
                continue
            safe_frame = {"filename": f"src/api/{match[1]}", "lineno": line, "in_app": True}
            function = frame.get("function")
            if isinstance(function, str) and FUNCTION_NAME.fullmatch(function):
                safe_frame["function"] = function
            frames.append(safe_frame)
        exceptions.append({"type": name, **({"stacktrace": {"frames": frames}} if frames else {})})
    if exceptions:
        cleaned["exception"] = {"values": exceptions}
        # Let Sentry distinguish exceptions by class and stack within each application error code.
        cleaned["fingerprint"] = [code, "{{ default }}"]
    return cleaned


def scrub_span(span: SpanJSON, _hint: Hint) -> SpanJSON:
    """Reduce a performance span to allowlisted names and attributes."""
    name = span["name"] if span["name"] in PERFORMANCE_SPANS else "api.operation"
    attributes = span.get("attributes", {})
    safe: Attributes = {"sentry.platform": "python"}
    run_id = safe_run_id(attributes.get("run_id"))
    release = safe_release(attributes.get("sentry.release"))
    status = attributes.get("http.response.status_code")
    if run_id:
        safe["run_id"] = run_id
    if release:
        safe["sentry.release"] = release
    if type(status) is int and 100 <= status <= 599:
        safe["http.response.status_code"] = status
    return {
        "name": name, "start_timestamp": span["start_timestamp"],
        "end_timestamp": span.get("end_timestamp", span["start_timestamp"]),
        "trace_id": span["trace_id"], "span_id": span["span_id"],
        "is_segment": True, "status": "error" if span["status"] == "error" else "ok", "attributes": safe,
    }


def configure_error_tracking() -> bool:
    """Initialize error tracking from runtime configuration if a DSN is available."""
    dsn = os.getenv("SENTRY_DSN", "").strip()
    if not dsn:
        return False
    try:
        sentry_sdk.init(
            dsn=dsn, release=release_sha(), default_integrations=False, auto_session_tracking=False,
            send_client_reports=False, attach_stacktrace=False, max_breadcrumbs=0, max_request_body_size="never",
            data_collection={
                "user_info": False, "cookies": {"mode": "off"}, "http_bodies": [],
                "url_query_params": {"mode": "off"}, "http_headers": {"request": {"mode": "off"}},
                "stack_frame_variables": False, "frame_context_lines": 0,
            },
            traces_sample_rate=0.01, before_send=scrub_error, before_send_span=scrub_span,
        )
        return True
    except Exception as exc:
        log_event(logging.ERROR, "sentry.configure", "failed", code="SENTRY_INIT_FAILED", error=exc)
        return False


def report_failure(
    code: str, run_id: UUID | None = None, error: BaseException | None = None, *, route: ErrorRoute | None = None,
) -> None:
    """Send an allowlisted error code with optional run, exception, and route metadata."""
    if code not in ERROR_CODES or not sentry_sdk.is_initialized():
        return
    tags = {"error_code": code, **({"run_id": str(run_id)} if run_id else {})}
    if route is not None:
        tags.update({"http.method": route.method, "http.route": route.template})
    try:
        if error is None:
            sentry_sdk.capture_event({"message": code, "tags": tags})
        else:
            sentry_sdk.capture_exception(error, tags=tags)
    except Exception as exc:
        log_event(logging.ERROR, "sentry.capture", "failed", code="SENTRY_CAPTURE_FAILED", error=exc)


@contextmanager
def performance_span(name: Literal["api.request", "api.simulation"], run_id: UUID | None = None) -> Iterator[Span | None]:
    """Yield a timing span when tracking is enabled, or None."""
    if not sentry_sdk.is_initialized():
        yield None
        return
    release = safe_release(sentry_sdk.get_client().options.get("release"))
    with sentry_sdk.start_span(name=name, parent_span=None, active=False, attributes={
        "run_id": str(run_id) if run_id else "", "sentry.release": release,
    }) as span:
        yield span
