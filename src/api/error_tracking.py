"""Explicit error and performance reporting with a narrow outbound allowlist."""

import os
import re
from contextlib import contextmanager, suppress
from pathlib import Path
from subprocess import DEVNULL, SubprocessError, check_output
from typing import Iterator, Literal
from uuid import UUID

import sentry_sdk
from sentry_sdk.traces import Span
from sentry_sdk.types import Attributes, Event, Hint, SpanJSON

ERROR_CODES = frozenset({
    "STARTUP_FAILED", "INTERNAL_ERROR", "STORAGE_UNAVAILABLE", "PROVIDER_UNAVAILABLE",
    "RUN_INTERRUPTED", "RUN_TIMEOUT", "MODEL_OUTPUT_INVALID", "CITATION_INVALID",
})
PERFORMANCE_SPANS = frozenset({"api.request", "api.simulation"})
COMMIT = re.compile(r"[a-f0-9]{40}")
RUN_ID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", re.IGNORECASE)
SOURCE = re.compile(r"src/api/[a-z_]+\.py")


def safe_release(value: object) -> str:
    return value if isinstance(value, str) and COMMIT.fullmatch(value) else ""


def release_sha() -> str:
    release = safe_release(os.getenv("SENTRY_RELEASE") or os.getenv("RENDER_GIT_COMMIT"))
    if release:
        return release
    with suppress(OSError, SubprocessError, UnicodeError):
        return safe_release(check_output(
            ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[2],
            text=True, timeout=1, stderr=DEVNULL,
        ).strip())
    return ""


def safe_run_id(value: object) -> str | None:
    return value if isinstance(value, str) and RUN_ID.fullmatch(value) else None


def scrub_error(event: Event, _hint: Hint) -> Event | None:
    tags = event.get("tags") or {}
    code = tags.get("error_code")
    if not isinstance(code, str) or code not in ERROR_CODES:
        return None
    release = safe_release(event.get("release"))
    public_tags = {"error_code": code, **({"release": release} if release else {})}
    run_id = safe_run_id(tags.get("run_id"))
    if run_id:
        public_tags["run_id"] = run_id
    cleaned: Event = {
        "event_id": event["event_id"], "timestamp": event["timestamp"], "level": "error",
        "platform": "python", "message": code, "tags": public_tags, "fingerprint": [code],
    }
    if release:
        cleaned["release"] = release
    frames = []
    for error in (event.get("exception") or {}).get("values", []):
        for frame in (error.get("stacktrace") or {}).get("frames", []):
            filename, line = frame.get("filename"), frame.get("lineno")
            if isinstance(filename, str) and SOURCE.fullmatch(filename) and type(line) is int:
                frames.append({"filename": filename, "lineno": line})
    if frames:
        cleaned["exception"] = {"values": [{"type": code, "stacktrace": {"frames": frames}}]}
    return cleaned


def scrub_span(span: SpanJSON, _hint: Hint) -> SpanJSON:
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
    dsn = os.getenv("SENTRY_DSN", "").strip()
    if not dsn:
        return False
    with suppress(ValueError):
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
    return False


def report_failure(code: str, run_id: UUID | None = None, error: BaseException | None = None) -> None:
    if code not in ERROR_CODES or not sentry_sdk.is_initialized():
        return
    tags = {"error_code": code, **({"run_id": str(run_id)} if run_id else {})}
    with suppress(Exception):
        if error is None:
            sentry_sdk.capture_event({"message": code, "tags": tags})
        else:
            sentry_sdk.capture_exception(error, tags=tags)


@contextmanager
def performance_span(name: Literal["api.request", "api.simulation"], run_id: UUID | None = None) -> Iterator[Span | None]:
    if not sentry_sdk.is_initialized():
        yield None
        return
    release = safe_release(sentry_sdk.get_client().options.get("release"))
    with sentry_sdk.start_span(name=name, parent_span=None, active=False, attributes={
        "run_id": str(run_id) if run_id else "", "sentry.release": release,
    }) as span:
        yield span
