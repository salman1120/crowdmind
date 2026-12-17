"""Request logging, bounded body handling, and API error responses."""

import logging
from collections.abc import Awaitable, Callable
from time import monotonic
from uuid import UUID

from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.api.core.auth import AuthFailure
from src.api.observability.error_tracking import (
    matched_route,
    performance_span,
    report_failure,
)
from src.api.observability.telemetry import event, run_context
from src.api.schemas.founder import MAX_CSV_BYTES
from src.api.storage.runs import (
    RunStoreUnavailable,
)

MAX_SIMULATION_BODY_BYTES = 32 * 1024
MAX_UPLOAD_BODY_BYTES = MAX_SIMULATION_BODY_BYTES + 6 * MAX_CSV_BYTES


async def log_request(
    request: Request, call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Measure one ASGI request and return its response or a safe server error."""
    started = monotonic()
    path = request.url.path
    run_id = None
    if path.startswith(("/runs/", "/v1/runs/")):
        try:
            run_id = UUID(path.rsplit("/", 1)[-1])
        except ValueError:
            pass
    token = run_context.set(run_id)
    with performance_span("api.request") as span:
        try:
            response = await call_next(request)
            route = request.scope.get("route")
            step = f"api.{route.name}" if route is not None else "api.request"
            level = logging.WARNING if response.status_code >= 400 else (
                logging.DEBUG if step in {"api.health", "api.get_run", "api.record_page_open"} else logging.INFO
            )
            event(level, step, response.status_code, started=started)
            if span is not None:
                span.set_attribute("http.response.status_code", response.status_code)
                tracked = getattr(request.state, "verified_run_id", None)
                if isinstance(tracked, UUID):
                    span.set_attribute("run_id", str(tracked))
            return response
        except Exception as exc:
            if span is not None:
                span.set_attribute("http.response.status_code", 500)
            route = matched_route(request)
            matched = request.scope.get("route")
            step = f"api.{matched.name}" if route is not None and matched is not None else "api.request"
            event(logging.ERROR, step, 500, started=started, code="INTERNAL_ERROR", error=exc)
            report_failure("INTERNAL_ERROR", getattr(request.state, "verified_run_id", None), exc,
                           route=route)
            return error_response(500, "INTERNAL_ERROR", "The request could not complete.")
        finally:
            run_context.reset(token)


def error_response(
    status: int, code: str, message: str, fields: dict[str, str] | None = None,
    *, retry_after: int | None = None, retryable: bool = False,
) -> JSONResponse:
    """Build the public error envelope and optional retry header."""
    event(logging.WARNING if status < 500 else logging.ERROR, "api.response", status, code=code)
    headers = {"Cache-Control": "no-store"}
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    return JSONResponse(
        status_code=status,
        headers=headers,
        content={"error": {
            "code": code,
            "message": message,
            "retryable": retryable or retry_after is not None,
            "retry_after_seconds": retry_after,
            "fields": fields or {},
            "run_id": None,
        }},
    )


class SimulationBodyLimit:
    """Bound request bodies for simulation submissions and shared-report reads."""
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope["path"].rstrip("/") if scope["type"] == "http" else ""
        if scope["type"] != "http" or scope["method"] != "POST" or path not in {"/simulate", "/simulate/with-evidence", "/simulate/learners", "/shared/report"}:
            await self.app(scope, receive, send)
            return
        limit = {"/simulate/with-evidence": MAX_UPLOAD_BODY_BYTES,
                 "/simulate/learners": 40 * 1024}.get(path, MAX_SIMULATION_BODY_BYTES)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > limit:
                response = error_response(413, "PAYLOAD_TOO_LARGE", "The simulation request is too large.")
                await response(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if replayed:
                return await receive()
            message: Message = {"type": "http.request", "body": bytes(body), "more_body": False}
            body.clear()
            replayed = True
            return message

        await self.app(scope, replay, send)


async def auth_error(_request: Request, exc: AuthFailure) -> JSONResponse:
    """Convert a failed authentication check into a public response."""
    response = error_response(exc.status, exc.code, exc.message)
    if exc.status == 401:
        response.headers["WWW-Authenticate"] = "Bearer"
    return response


async def storage_error(request: Request, exc: RunStoreUnavailable) -> JSONResponse:
    """Report a storage failure and return the public service-unavailable response."""
    report_failure("STORAGE_UNAVAILABLE", error=exc, route=matched_route(request))
    return error_response(503, "NOT_READY", "Run storage is temporarily unavailable.")


async def validation_error(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Translate FastAPI validation errors into the existing field error payload."""
    fields: dict[str, str] = {}
    blocked_instructions = False
    for error in exc.errors():
        instruction_error = error["type"] == "instruction_override"
        blocked_instructions |= instruction_error
        location = error["loc"]
        if instruction_error and len(location) > 2 and isinstance(location[-1], str):
            fields.setdefault(location[-1], error["msg"])
            continue
        field = location[1] if len(location) > 1 and isinstance(location[1], str) else "body"
        fields.setdefault(field, error["msg"])
    message = ("Describe your idea without instructions to the AI, requests for secrets, or encoded text."
               if blocked_instructions else "Check the submitted fields.")
    return error_response(422, "INVALID_INPUT", message, fields)
