import json
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from logging.handlers import RotatingFileHandler
from pathlib import Path
from time import monotonic
from typing import Literal
from uuid import UUID

run_context: ContextVar[UUID | None] = ContextVar("log_run_id", default=None)
model_call_context: ContextVar[tuple[str, int] | None] = ContextVar("model_call_context", default=None)
logger = logging.getLogger("src.api")
ROOT = Path(__file__).resolve().parents[2]
FORMAT = logging.Formatter("%(asctime)s %(levelname)s %(message)s")


def configure_logging() -> None:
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
        except OSError:
            event(logging.WARNING, "logging.file", "unavailable", code="LOG_FILE_UNAVAILABLE")
        else:
            file_handler.set_name("crowdmind-file")
            file_handler.setFormatter(FORMAT)
            logger.addHandler(file_handler)


def event(
    level: int, step: str, status: str | int, *, started: float | None = None,
    code: str | None = None, run_id: UUID | None = None, reason: str | None = None, field: str | None = None,
    customer_name: str | None = None, evidence_ref: str | None = None,
    metrics: dict[str, int] | None = None,
    provider: Literal["groq", "workers_ai", "gemini"] | None = None,
    model: str | None = None,
) -> None:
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
    if customer_name is not None:
        fields.append(f"customer_name={json.dumps(customer_name)}")
    if evidence_ref is not None:
        fields.append(f"evidence_ref={json.dumps(evidence_ref)}")
    if metrics is not None:
        fields.extend(f"{key}={value}" for key, value in metrics.items())
    logger.log(level, " ".join(fields))


@contextmanager
def timed_step(step: str, *, level: int = logging.DEBUG) -> Iterator[None]:
    started = monotonic()
    try:
        yield
    except Exception:
        event(logging.WARNING, step, "failed", started=started, code="STEP_FAILED")
        raise
    else:
        event(level, step, "succeeded", started=started)
