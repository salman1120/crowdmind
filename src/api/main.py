"""Compose the Crowd Mind ASGI app at its stable Uvicorn entry point."""

import os

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from src.api.core.auth import AuthFailure
from src.api.core.config import frontend_origins, load_local_config
from src.api.core.lifecycle import lifespan
from src.api.observability.telemetry import configure_logging
from src.api.routes import runs, status, submissions
from src.api.routes.http import (
    SimulationBodyLimit,
    auth_error,
    log_request,
    storage_error,
    validation_error,
)
from src.api.storage.runs import RunStoreUnavailable

is_local_dev = load_local_config()
configure_logging()

app = FastAPI(title="Crowd Mind", lifespan=lifespan)
app.middleware("http")(log_request)
app.add_middleware(SimulationBodyLimit)
app.add_middleware(
    CORSMiddleware,
    allow_origins=frontend_origins(
        os.environ.get("FRONTEND_ORIGIN") or "http://localhost:3000",
        local_dev=is_local_dev,
    ),
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
app.exception_handler(AuthFailure)(auth_error)
app.exception_handler(RunStoreUnavailable)(storage_error)
app.exception_handler(RequestValidationError)(validation_error)
app.include_router(status.router)
app.include_router(submissions.router)
app.include_router(runs.router)
