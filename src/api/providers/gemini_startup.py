"""One synthetic check from the deployed server's network at API startup."""

import json
import logging
import os
import re
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import urlopen

from src.api.observability.telemetry import logger
from src.api.providers.model_providers import (
    DEFAULT_GEMINI_MODEL,
    GeminiProvider,
    gemini_error_details,
    gemini_generate_request,
)

PROBE_TIMEOUT_SECONDS = 5
IP_INFO_URL = "https://ipinfo.io/json"


def check_gemini_startup() -> GeminiProvider | None:
    """Probe the configured Gemini endpoint and return a healthy client when available."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return None

    model = os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
    request = gemini_generate_request(api_key, model, {
        "contents": [{"role": "user", "parts": [{"text": "Reply with OK"}]}],
        "generationConfig": {"maxOutputTokens": 16},
    })
    http_status: int | None = None
    reason = "unavailable"
    outcome = "transport_error"
    try:
        with urlopen(request, timeout=PROBE_TIMEOUT_SECONDS) as response:
            http_status = response.status
        outcome = "succeeded" if 200 <= http_status < 300 else "http_error"
    except HTTPError as error:
        http_status = error.code
        outcome = "http_error"
        with error:
            reason, _, _ = gemini_error_details(error)
    except (OSError, HTTPException):
        pass

    logger.log(
        logging.INFO if outcome == "succeeded" else logging.WARNING,
        "[CM] step=gemini.startup_probe status=%s http_status=%s egress_country=%s google_reason=%s",
        outcome, http_status if http_status is not None else "unavailable",
        _egress_country(), reason,
    )
    return GeminiProvider(api_key, model) if outcome == "succeeded" else None


def _egress_country() -> str:
    try:
        with urlopen(IP_INFO_URL, timeout=PROBE_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read(4096))
    except HTTPError as error:
        error.close()
        return "unavailable"
    except (OSError, HTTPException, ValueError, RecursionError):
        return "unavailable"
    country = payload.get("country") if isinstance(payload, dict) else None
    return country if isinstance(country, str) and re.fullmatch(r"[A-Z]{2}", country) else "unavailable"
