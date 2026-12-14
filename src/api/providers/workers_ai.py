"""Authenticated, schema-validated Cloudflare Workers AI text generation."""

import json
import logging
import os
from http.client import HTTPException
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableLambda

from src.api.observability.model_usage import current_usage
from src.api.observability.telemetry import event, model_call_context
from src.api.providers.model_providers import (
    WORKERS_AI_TIMEOUT_SECONDS,
    Messages,
    Model,
    WorkersAIRequestError,
    retry_after_seconds,
)
from src.api.schemas.provider_status import ProviderFailureCode

WORKERS_AI_MODEL = "@cf/openai/gpt-oss-20b"


class WorkersAIProvider:
    """Issue schema-constrained inference requests to Cloudflare Workers AI."""
    def __init__(self, account: str, api_token: str) -> None:
        self.url = f"https://api.cloudflare.com/client/v4/accounts/{quote(account, safe='')}/ai/v1/responses"
        self.api_token = api_token

    @classmethod
    def from_env(cls) -> "WorkersAIProvider | None":
        """Return a configured Workers AI client or None when required settings are absent."""
        account = os.getenv("CLOUDFLARE_ACCOUNT_ID")
        token = os.getenv("CLOUDFLARE_API_TOKEN")
        return cls(account, token) if account and token else None

    def structured(self, schema: type[Model]) -> Runnable[Messages, Model]:
        """Return a runnable that validates provider output against the supplied schema."""
        response_schema = schema.model_json_schema()

        def invoke(messages: Messages) -> Model:
            step, completion = model_call_context.get() or ("model.request", 2048)
            inputs = []
            for message in messages:
                if not isinstance(message.content, str):
                    raise TypeError("Expected text messages")
                role = "system" if isinstance(message, SystemMessage) else "assistant" if isinstance(message, AIMessage) else "user"
                inputs.append({"role": role, "content": message.content})

            request = Request(self.url, data=json.dumps({
                "model": WORKERS_AI_MODEL,
                "input": inputs,
                "max_output_tokens": completion,
                "reasoning": {"effort": "low"},
                "text": {"format": {
                    "type": "json_schema", "name": schema.__name__, "schema": response_schema, "strict": False,
                }},
            }).encode(), headers={"Content-Type": "application/json"})
            request.add_unredirected_header("Authorization", f"Bearer {self.api_token}")
            started = monotonic()
            event(logging.INFO, step, "model_dispatched", provider="workers_ai", model=WORKERS_AI_MODEL)
            collector = current_usage.get()
            if collector is not None:
                collector.dispatch(step, "workers_ai", WORKERS_AI_MODEL)
            try:
                with urlopen(request, timeout=WORKERS_AI_TIMEOUT_SECONDS) as response:
                    payload = json.load(response)
            except HTTPError as exc:
                with exc:
                    provider_code = workers_ai_error_code(exc)
                    code = ProviderFailureCode.NOT_FOUND if provider_code == 5007 else None
                    failure = WorkersAIRequestError(exc.code, retry_after_seconds(exc.headers.get("Retry-After")), code)
                metrics = {"http_status": exc.code}
                if provider_code is not None:
                    metrics["workers_ai_code"] = provider_code
                event(logging.WARNING, step, "model_http_failed", started=started, provider="workers_ai",
                      model=WORKERS_AI_MODEL, code=failure.code, metrics=metrics)
                raise failure from None
            except (OSError, HTTPException) as exc:
                timeout = isinstance(exc, TimeoutError) or (
                    isinstance(exc, URLError) and isinstance(exc.reason, TimeoutError)
                )
                failure = WorkersAIRequestError(code=ProviderFailureCode.TIMEOUT if timeout else None)
                event(logging.WARNING, step, "model_transport_failed", started=started, provider="workers_ai",
                      model=WORKERS_AI_MODEL, code=failure.code)
                raise failure from None
            except (ValueError, RecursionError):
                event(logging.WARNING, step, "model_output_invalid", provider="workers_ai", model=WORKERS_AI_MODEL,
                      reason="INVALID_RESPONSE_JSON")
                raise OutputParserException("Workers AI returned invalid response JSON") from None

            usage = payload.get("usage") if isinstance(payload, dict) else None
            if isinstance(usage, dict):
                metrics = {key: value for key in ("input_tokens", "output_tokens", "total_tokens")
                           if type(value := usage.get(key)) is int and value >= 0}
                if collector is not None:
                    collector.tokens(step, "workers_ai", WORKERS_AI_MODEL,
                                     metrics.get("input_tokens"), metrics.get("output_tokens"))
                event(logging.INFO, step, "model_usage", started=started, provider="workers_ai",
                      model=WORKERS_AI_MODEL, metrics=metrics)
            try:
                text = "".join(part["text"] for item in payload["output"] if item["type"] == "message"
                               for part in item["content"] if part["type"] == "output_text")
                return schema.model_validate_json(text)
            except (AttributeError, KeyError, TypeError, ValueError):
                event(logging.WARNING, step, "model_output_invalid", provider="workers_ai", model=WORKERS_AI_MODEL,
                      reason="RESPONSE_VALIDATION_FAILED")
                raise OutputParserException("Workers AI did not return schema-valid output") from None

        return RunnableLambda(invoke)


def workers_ai_error_code(error: HTTPError) -> int | None:
    """Map a Workers AI failure to the public diagnostic code."""
    try:
        payload = json.loads(error.read(8192))
    except (OSError, HTTPException, ValueError, RecursionError):
        return None
    if not isinstance(payload, dict):
        return None
    errors = payload.get("errors")
    detail = errors[0] if isinstance(errors, list) and errors else payload.get("error")
    code = detail.get("code") if isinstance(detail, dict) else None
    return code if type(code) is int and 0 < code < 100_000 else None
