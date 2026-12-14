"""Development configuration and frontend origin validation."""

import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv




def load_local_config() -> bool:
    is_local_dev = os.environ.get("APP_ENV", "development") == "development" and not os.environ.get("RENDER")
    if is_local_dev:
        load_dotenv(Path(__file__).parents[1] / ".env", override=False)
    return is_local_dev


def frontend_origins(origin: str, *, local_dev: bool) -> list[str]:
    loopback = ["http://localhost:3000", "http://127.0.0.1:3000"]
    return loopback if local_dev and origin in loopback else [origin]


def require_https_origin(origin: str) -> None:
    try:
        parsed = urlsplit(origin)
        port = parsed.port
    except ValueError:
        parsed, port = None, None
    if (
        parsed is None or parsed.scheme != "https" or not parsed.hostname
        or origin != f"https://{parsed.netloc}" or parsed.username is not None
        or parsed.netloc != f"{parsed.hostname}{f':{port}' if port else ''}"
        or any(char not in "abcdefghijklmnopqrstuvwxyz0123456789.-" for char in parsed.hostname)
        or port == 443
    ):
        raise RuntimeError("Set FRONTEND_ORIGIN to the exact HTTPS frontend origin.")
