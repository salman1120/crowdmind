"""Send synthetic examples through the app's Gemini adapter from a local checkout."""

import argparse
import json
import logging
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from dotenv import dotenv_values
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ValidationError

from src.api.providers import model_providers
from src.api.providers.groq_routing import STEP_LIMITS
from src.api.schemas.learner_models import LearnerPanel, LearnerRoundDraft
from src.api.providers.model_providers import DEFAULT_GEMINI_MODEL, GeminiProvider, GeminiRequestError
from src.api.schemas.product import (
    BiasFlags, DebateRound, ObjectionNames, PersonaAnswers, PersonaPanel, QualityCheck, SearchPhrase,
)
from src.api.observability.telemetry import model_call_context


def examples() -> list[tuple[str, type[BaseModel], dict]]:
    ids = range(1, 6)
    votes = [
        {"persona_id": i, "decision": "UNDERSTOOD", "sentence_id": None, "reason": f"Example {i} is clear."}
        for i in ids
    ]
    score = {"score": 4, "note": "The example supports this response."}
    return [
        ("category", SearchPhrase, {"phrase": "weekday lunch", "city": "Bengaluru"}),
        ("personas_sample", PersonaPanel, {"customers": [
            {"name": f"Persona {i}", "decision": "NO", "reason": "No trial.", "evidence_ref": "c1"} for i in ids
        ]}),
        ("persona_vote_2", PersonaAnswers, {"answers": [
            {"persona_id": i, "decision": "NO", "reason": "No trial."} for i in ids
        ]}),
        ("debate_round_1", DebateRound, {
            "turns": [{"persona_id": i, "decision": "NO", "text": "I want a trial.", "objection": "No trial"} for i in ids],
            "better_offer": {"kind": "plan", "summary": "Add a trial.", "price_inr": None},
        }),
        ("bias_recheck", BiasFlags, {"flags": [{"persona_id": 1, "blocker": "No trial."}]}),
        ("objection_names", ObjectionNames, {"names": ["No trial"]}),
        ("quality_judge", QualityCheck, {
            "reason_support": score, "objection_alignment": score, "offer_fit": score,
            "unsupported_persona_ids": [],
        }),
        ("learner_personas", LearnerPanel, {"votes": votes}),
        ("learner_debate_1", LearnerRoundDraft, {
            "votes": votes, "rewrite": {"sentence_id": 1, "replacement": "Heat moves.", "rationale": "Shorter."},
        }),
    ]


def main() -> int:
    cases = examples()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", action="append", choices=[step for step, _, _ in cases])
    selected = parser.parse_args().step
    logging.disable(logging.CRITICAL)
    env = dotenv_values(Path(__file__).resolve().parents[1] / "src/api/.env", interpolate=False)
    key = (env.get("GEMINI_API_KEY") or "").strip()
    if not key:
        print("GEMINI_API_KEY is missing.")
        return 1
    urlopen = model_providers.urlopen

    def inspect(request, *, timeout):
        try:
            return urlopen(request, timeout=timeout)
        except HTTPError as exc:
            with exc:
                raw = exc.read(16_384)
            try:
                error = json.loads(raw)["error"]
                violations = [
                    item for detail in error.get("details", []) if isinstance(detail, dict)
                    for item in detail.get("fieldViolations", [])
                    if isinstance(item, dict)
                ]
                safe = {
                    "message": error.get("message"),
                    "fieldViolations": [
                        {k: item[k] for k in ("field", "description") if k in item} for item in violations
                    ],
                }
                print(json.dumps(safe).replace(key, "[redacted]"), flush=True)
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
            raise HTTPError(request.full_url, exc.code, "Gemini rejected request", exc.headers, BytesIO(raw)) from None

    provider = GeminiProvider(key, (env.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL)
    failed = False
    with patch.object(model_providers, "urlopen", inspect):
        for step, schema, example in cases:
            if selected and step not in selected:
                continue
            scope = model_call_context.set((step, STEP_LIMITS[step][1]))
            try:
                provider.structured(schema).invoke([
                    SystemMessage(content="Copy the synthetic JSON exactly, including every array item and ID."),
                    HumanMessage(content=json.dumps(example)),
                ])
                print(f"{step}: response validated", flush=True)
            except GeminiRequestError as exc:
                status = f"HTTP {exc.status} " if exc.status is not None else ""
                print(f"{step}: {status}{exc.code}", flush=True)
                failed = True
            except ValidationError as exc:
                types = sorted({str(issue["type"]) for issue in exc.errors(
                    include_url=False, include_context=False, include_input=False,
                )})
                print(f"{step}: output validation failed ({', '.join(types)})", flush=True)
                failed = True
            except (OutputParserException, TimeoutError) as exc:
                print(f"{step}: {type(exc).__name__}", flush=True)
                failed = True
            finally:
                model_call_context.reset(scope)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
