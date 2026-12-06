"""One synthetic check from the deployed server's network at API startup."""

import json
import logging
import os
import re
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import urlopen

from .model_providers import DEFAULT_GEMINI_MODEL, GeminiProvider, gemini_generate_request
from .telemetry import logger

PROBE_TIMEOUT_SECONDS = 5
IP_INFO_URL = "https://ipinfo.io/json"


def check_gemini_startup() -> GeminiProvider | None:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return None

    model = os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
    request = gemini_generate_request(api_key, model, {
        "contents": [{"role": "user", "parts": [{"text": "Reply with OK"}]}],
        "generationConfig": {"maxOutputTokens": 16},
    })
    http_status: int | None = None
    message = ""
    outcome = "transport_error"
    try:
        with urlopen(request, timeout=PROBE_TIMEOUT_SECONDS) as response:
            http_status = response.status
        outcome = "succeeded" if 200 <= http_status < 300 else "http_error"
    except HTTPError as error:
        http_status = error.code
        outcome = "http_error"
        with error:
            message = _google_error_message(error, api_key)
    except (OSError, HTTPException):
        pass

    logger.log(
        logging.INFO if outcome == "succeeded" else logging.WARNING,
        "[CM] step=gemini.startup_probe status=%s http_status=%s egress_country=%s google_message=%s",
        outcome, http_status if http_status is not None else "unavailable",
        _egress_country(), json.dumps(message),
    )
    return GeminiProvider(api_key, model) if outcome == "succeeded" else None


def _google_error_message(error: HTTPError, api_key: str) -> str:
    try:
        payload = json.loads(error.read(16_384))
    except (OSError, HTTPException, ValueError, RecursionError):
        return ""
    detail = payload.get("error") if isinstance(payload, dict) else None
    message = detail.get("message") if isinstance(detail, dict) else None
    if not isinstance(message, str):
        return ""
    for value in (api_key, quote(api_key, safe="")):
        message = message.replace(value, "[redacted]")
    return " ".join(message.split())[:200]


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
