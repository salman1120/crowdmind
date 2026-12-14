"""Verify Supabase bearer tokens and return authenticated owner identities."""

import logging
import os
from functools import lru_cache
from time import monotonic
from typing import Annotated, Any
from urllib.parse import urlsplit
from uuid import UUID

import jwt
from fastapi import Depends, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError, PyJWTError

from src.api.observability.telemetry import event, timed_step
from src.api.storage.runs import RunStore, get_store

bearer = HTTPBearer(auto_error=False)
ALGORITHMS = ("ES256", "RS256")
JWKS_REFRESH_SECONDS = 30


class AuthFailure(Exception):
    """Authentication error carrying the public HTTP status and error code."""
    def __init__(self, status: int, code: str, message: str) -> None:
        self.status = status
        self.code = code
        self.message = message


class ThrottledJWKS(PyJWKClient):
    """Extend PyJWT's refresh cooldown to upstream failures."""

    def __init__(self, uri: str) -> None:
        super().__init__(uri, timeout=5, cooldown_duration=JWKS_REFRESH_SECONDS)
        self._retry_at = 0.0

    def fetch_data(self) -> Any:
        # PyJWT serializes signing-key lookups and caches successful fetches.
        """Return the JWK set, throttling repeated fetches after a provider failure."""
        if monotonic() < self._retry_at:
            raise PyJWKClientConnectionError("Signing keys temporarily unavailable.")
        try:
            keys = super().fetch_data()
        except (PyJWTError, ValueError) as exc:
            self._retry_at = monotonic() + JWKS_REFRESH_SECONDS
            event(logging.WARNING, "auth.jwks_refresh", "failed", code="JWKS_REFRESH_FAILED", error=exc)
            raise PyJWKClientConnectionError("Signing keys temporarily unavailable.") from None
        event(logging.INFO, "auth.jwks_refresh", "succeeded")
        return keys


@lru_cache(maxsize=4)
def jwks_client(issuer: str) -> PyJWKClient:
    """Return the cached signing-key client for a Supabase issuer."""
    return ThrottledJWKS(f"{issuer}/.well-known/jwks.json")


def supabase_issuer() -> str:
    """Return the configured Supabase issuer used to validate access tokens."""
    base = os.environ.get("SUPABASE_URL", "").strip().rstrip("/").removesuffix("/rest/v1")
    try:
        parsed = urlsplit(base)
    except ValueError:
        raise AuthFailure(503, "NOT_READY", "Supabase authentication is not configured.") from None
    if parsed.scheme != "https" or not parsed.hostname or parsed.path or parsed.query or parsed.fragment:
        raise AuthFailure(503, "NOT_READY", "Supabase authentication is not configured.")
    return f"{base}/auth/v1"


@timed_step("auth.verify")
def require_user(
    response: Response,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    store: Annotated[RunStore, Depends(get_store)],
) -> UUID:
    """Validate a bearer token and return its user UUID or raise AuthFailure."""
    if credentials is None:
        raise AuthFailure(401, "AUTH_REQUIRED", "Sign in to continue.")

    token = credentials.credentials
    issuer = supabase_issuer()
    try:
        if jwt.get_unverified_header(token).get("alg") not in ALGORITHMS:
            raise jwt.InvalidAlgorithmError()
        key = jwks_client(issuer).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token, key=key.key, algorithms=[key.algorithm_name],
            audience="authenticated", issuer=issuer,
            options={"require": ["exp", "sub", "email", "role"]},
        )
        user_id = UUID(claims["sub"])
        email = claims["email"]
        if claims["role"] != "authenticated" or claims.get("is_anonymous") or not isinstance(email, str) or "@" not in email:
            raise jwt.InvalidTokenError()
    except PyJWKClientConnectionError as exc:
        event(logging.ERROR, "auth.verify_session", "unavailable", code="JWKS_CONNECTION_FAILED", error=exc)
        raise AuthFailure(503, "NOT_READY", "Authentication is temporarily unavailable.") from None
    except (PyJWTError, ValueError, TypeError) as exc:
        event(logging.DEBUG, "auth.verify_session", "rejected", code="INVALID_SESSION", error=exc)
        raise AuthFailure(401, "INVALID_SESSION", "Sign in again to continue.") from None

    if store.is_disposable(user_id, email):
        raise AuthFailure(403, "DISPOSABLE_EMAIL", "Use a non-disposable email address to continue.")
    response.headers["Cache-Control"] = "no-store"
    return user_id
