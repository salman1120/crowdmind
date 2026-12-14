"""Emit scoped, privacy-safe application logs and timing events."""

import logging
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from logging.handlers import RotatingFileHandler
from pathlib import Path
from time import monotonic
from typing import Literal, get_args
from urllib.error import HTTPError
from uuid import UUID

from pydantic import ValidationError
from pydantic_core import ErrorType

run_context: ContextVar[UUID | None] = ContextVar("log_run_id", default=None)
model_call_context: ContextVar[tuple[str, int] | None] = ContextVar("model_call_context", default=None)
logger = logging.getLogger("src.api")
ROOT = Path(__file__).resolve().parents[3]
API_ROOT = Path(__file__).resolve().parents[1]
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_.]{0,159}")
VALIDATION_RULES = frozenset(get_args(ErrorType))
FORMAT = logging.Formatter("%(asctime)s %(levelname)s %(message)s")


def configure_logging() -> None:
    """Configure console and optional rotating file logging from the environment."""
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    logger.setLevel({
        "DEBUG": logging.DEBUG, "INFO": logging.INFO, "WARN": logging.WARNING,
        "WARNING": logging.WARNING, "ERROR": logging.ERROR,
    }.get(level, logging.INFO))
    if not any(handler.get_name() == "crowdmind-console" for handler in logger.handlers):
        handler = logging.StreamHandler()
        handler.set_name("crowdmind-console")
        handler.setFormatter(FORMAT)
        logger.addHandler(handler)

    log_file = os.environ.get("LOG_FILE", "logs/api.log").strip()
    if log_file and not any(handler.get_name() == "crowdmind-file" for handler in logger.handlers):
        path = ROOT / Path(log_file).expanduser()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8",
            )
        except OSError as exc:
            event(logging.WARNING, "logging.file", "unavailable", code="LOG_FILE_UNAVAILABLE", error=exc)
        else:
            file_handler.set_name("crowdmind-file")
            file_handler.setFormatter(FORMAT)
            logger.addHandler(file_handler)


def exception_fields(error: BaseException) -> list[str]:
    """Return safe exception class, rule, and application frame fields for logs."""
    fields = []
    for prefix, exc in (("exception", error), ("cause", error.__cause__)):
        if exc is None:
            continue
        cls = type(exc)
        name = cls.__qualname__ if cls.__module__ == "builtins" else f"{cls.__module__}.{cls.__qualname__}"
        if IDENTIFIER.fullmatch(name):
            fields.append(f"{prefix}_type={name}")
        if isinstance(exc, HTTPError) and type(exc.code) is int:
            fields.append(f"{prefix}_http_status={exc.code}")
        if isinstance(exc, ValidationError):
            errors = exc.errors(include_input=False, include_context=False, include_url=False)
            rules = sorted({item["type"] if item["type"] in VALIDATION_RULES else "custom" for item in errors})
            if rules:
                fields.append(f"{prefix}_validation_rules={','.join(rules)}")
        tb = exc.__traceback__
        location = None
        while tb is not None:
            frame = tb.tb_frame.f_code
            path = Path(frame.co_filename)
            if path.is_relative_to(API_ROOT) and IDENTIFIER.fullmatch(frame.co_name):
                location = f"src/api/{path.relative_to(API_ROOT).as_posix()}:{tb.tb_lineno}:{frame.co_name}"
            tb = tb.tb_next
        if location:
            fields.append(f"{prefix}_at={location}")
    return fields


def event(
    level: int, step: str, status: str | int, *, started: float | None = None,
    code: str | None = None, run_id: UUID | None = None, reason: str | None = None, field: str | None = None,
    error: BaseException | None = None, http_status: int | None = None,
    metrics: dict[str, int] | None = None,
    provider: Literal["groq", "workers_ai", "gemini"] | None = None,
    model: str | None = None,
) -> None:
    """Emit a structured Crowd Mind event with optional safe diagnostic fields."""
    fields = ["[CM]", f"step={step}", f"status={status}"]
    bound_run_id = run_id or run_context.get()
    if bound_run_id is not None:
        fields.append(f"run_id={bound_run_id}")
    if started is not None:
        fields.append(f"duration_ms={(monotonic() - started) * 1000:.3f}")
    if code is not None:
        fields.append(f"error_code={code}")
    if reason is not None:
        fields.append(f"reason={reason}")
    if field is not None:
        fields.append(f"field={field}")
    if provider is not None:
        fields.append(f"provider={provider}")
    if model is not None:
        fields.append(f"model={model}")
    if http_status is not None:
        fields.append(f"http_status={http_status}")
    if error is not None:
        fields.extend(exception_fields(error))
    if metrics is not None:
        fields.extend(f"{key}={value}" for key, value in metrics.items())
    logger.log(level, " ".join(fields))


@contextmanager
def timed_step(step: str, *, level: int = logging.DEBUG) -> Iterator[None]:
    """Log a timed step and re-raise any exception after recording its safe fields."""
    started = monotonic()
    try:
        yield
    except Exception as exc:
        event(logging.WARNING, step, "failed", started=started, code="STEP_FAILED", error=exc)
        raise
    else:
        event(level, step, "succeeded", started=started)
