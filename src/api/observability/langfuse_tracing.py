"""Send only explicitly selected graph timing and usage fields to Langfuse."""

import json
import logging
import os
from base64 import b64encode
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from http.client import HTTPSConnection
from queue import Full, Queue
from secrets import token_hex
from threading import Lock, Thread
from time import time_ns
from typing import Literal, ParamSpec, TypeVar
from urllib.parse import urlsplit

from src.api.observability.telemetry import event

P = ParamSpec("P")
T = TypeVar("T")


@dataclass
class TokenCounts:
    """Optional input and output token totals reported for a traced model call."""
    input: int = 0
    output: int = 0


node_tokens: ContextVar[TokenCounts | None] = ContextVar("langfuse_node_tokens", default=None)


@dataclass(frozen=True)
class Export:
    """Allowlisted trace and observation data ready for export."""
    host: str
    port: int | None
    path: str
    auth: str
    body: bytes


_exports: Queue[Export] = Queue(maxsize=32)
_worker_lock = Lock()
_worker: Thread | None = None


def _send(batch: Export) -> None:
    connection = HTTPSConnection(batch.host, batch.port, timeout=2)
    try:
        connection.request("POST", batch.path, batch.body, {
            "Authorization": batch.auth,
            "Content-Type": "application/json",
            "x-langfuse-ingestion-version": "4",
        })
        with connection.getresponse() as response:
            if not 200 <= response.status < 300:
                event(logging.WARNING, "langfuse.export", "failed", code="LANGFUSE_HTTP_ERROR", http_status=response.status)
    finally:
        connection.close()


def _export_loop() -> None:
    while True:
        batch = _exports.get()
        try:
            _send(batch)
        except Exception as exc:
            event(logging.WARNING, "langfuse.export", "failed", code="LANGFUSE_EXPORT_FAILED", error=exc)
        finally:
            _exports.task_done()


def _enqueue(batch: Export) -> None:
    global _worker
    try:
        with _worker_lock:
            if _worker is None or not _worker.is_alive():
                _worker = Thread(target=_export_loop, name="langfuse-export", daemon=True)
                _worker.start()
        _exports.put_nowait(batch)
    except (Full, RuntimeError) as exc:
        event(logging.WARNING, "langfuse.export", "dropped",
              code="LANGFUSE_QUEUE_FULL" if isinstance(exc, Full) else "LANGFUSE_WORKER_FAILED", error=exc)


class GraphTrace:
    """Collect graph node timings and usage for a single run."""
    def __init__(
        self, name: Literal["product_panel", "learner_panel"],
        host: str = "", port: int | None = None, path: str = "", auth: str = "",
    ) -> None:
        self.name = name
        self.host, self.port, self.path, self.auth = host, port, path, auth
        self._spans: list[dict[str, object]] = []
        self._lock = Lock()
        self._trace_id = token_hex(16) if host else ""
        self._root_id = token_hex(8) if host else ""
        self._started = time_ns() if host else 0

    def _span(
        self, name: str, started: int, succeeded: bool, counts: TokenCounts | None = None,
    ) -> dict[str, object]:
        attributes: list[dict[str, object]] = [
            {"key": "langfuse.trace.name", "value": {"stringValue": self.name}},
        ]
        if counts is not None:
            usage = {"input": counts.input, "output": counts.output, "total": counts.input + counts.output}
            attributes.extend(
                {"key": f"langfuse.observation.metadata.{key}_tokens", "value": {"intValue": str(value)}}
                for key, value in usage.items()
            )
            if counts.input or counts.output:
                attributes.extend([
                    {"key": "langfuse.observation.type", "value": {"stringValue": "generation"}},
                    {"key": "langfuse.observation.usage_details", "value": {"stringValue": json.dumps(usage)}},
                ])
        span: dict[str, object] = {
            "name": name, "traceId": self._trace_id, "spanId": self._root_id if counts is None else token_hex(8),
            "kind": 1, "startTimeUnixNano": str(started), "endTimeUnixNano": str(max(started, time_ns())),
            "status": {"code": 1 if succeeded else 2},
            "attributes": attributes,
        }
        if counts is not None:
            span["parentSpanId"] = self._root_id
        return span

    def node(self, name: str, operation: Callable[P, T]) -> Callable[P, T]:
        """Wrap a graph node to capture timing, status, and usage without recording node inputs."""
        if not self.host:
            return operation

        @wraps(operation)
        def traced(*args: P.args, **kwargs: P.kwargs) -> T:
            started = time_ns()
            counts = TokenCounts()
            token = node_tokens.set(counts)
            succeeded = False
            try:
                result = operation(*args, **kwargs)
                succeeded = True
                return result
            finally:
                node_tokens.reset(token)
                span = self._span(name, started, succeeded, counts)
                with self._lock:
                    self._spans.append(span)

        return traced

    def finish(self, succeeded: bool) -> None:
        """Finalize the graph trace and export it when tracing is configured."""
        if not self.host:
            return
        with self._lock:
            if not self._spans:
                return
            spans = [self._span(self.name, self._started, succeeded), *self._spans]
        body = json.dumps({"resourceSpans": [{"scopeSpans": [{
            "scope": {"name": "crowdmind"}, "spans": spans,
        }]}]}).encode()
        _enqueue(Export(self.host, self.port, self.path, self.auth, body))


def graph_trace(name: Literal["product_panel", "learner_panel"]) -> GraphTrace:
    """Create an optionally exporting trace for the named graph."""
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    secret_key = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    if not public_key or not secret_key:
        return GraphTrace(name)
    base_url = os.getenv("LANGFUSE_BASE_URL") or os.getenv("LANGFUSE_HOST") or "https://cloud.langfuse.com"
    try:
        url = urlsplit(base_url)
        port = url.port
    except ValueError:
        url = None
    if url is None or url.scheme != "https" or not url.hostname or url.username is not None or url.query or url.fragment:
        event(logging.WARNING, "langfuse.config", "invalid")
        return GraphTrace(name)
    auth = "Basic " + b64encode(f"{public_key}:{secret_key}".encode()).decode("ascii")
    return GraphTrace(name, url.hostname, port, url.path.rstrip("/") + "/api/public/otel/v1/traces", auth)
