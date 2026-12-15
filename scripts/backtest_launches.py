"""Backtest Crowd Mind on blinded launch briefs with live inference and on-disk checkpoints."""

import argparse
import hashlib
import json
import logging
import os
import re
from pathlib import Path
from statistics import mean
from subprocess import check_output
from time import monotonic, sleep
from typing import Literal, TypeVar

from dotenv import load_dotenv
from groq import APIStatusError
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel, ConfigDict, Field

from src.api.providers.groq_budget import GroqBudget, ModelCapacityError
from src.api.providers.groq_routing import FAST_MODEL, REASONING_MODEL, STEP_LIMITS, GroqRouting
from src.api.providers.model_providers import DEFAULT_GEMINI_MODEL, GeminiProvider, GeminiRequestError, Messages
from src.api.schemas.evidence import Comment
from src.api.schemas.product import DebateRound, IdeaInput, LaunchOutlook, PersonaPanel, SearchPhrase, USDebateRound
from src.api.simulation.persona_evidence import InvalidPanelOutput
from src.api.simulation.simulation_graph import live_model, run_simulation

DATA = Path(__file__).resolve().parents[1] / "data/launch_backtest"
PANEL_BUY_CUTOFF = 35
HELD_OUT_COMMIT = "b6403f653ff66c47210a0b1482c112749bb75c70"
Model = TypeVar("Model", bound=BaseModel)


def verify_held_out(root: Path) -> None:
    """Refuse to evaluate a held-out cohort changed since its preregistration commit."""
    repo = DATA.parents[1]
    for filename in ("briefs.json", "outcomes.json"):
        path = root / filename
        tracked = path.relative_to(repo).as_posix()
        original = check_output(("git", "show", f"{HELD_OUT_COMMIT}:{tracked}"), cwd=repo)
        if path.read_bytes() != original:
            raise ValueError(f"Held-out {filename} differs from the preregistered cohort.")


class Brief(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    market: Literal["India", "United States"]
    category: str
    proposal: str
    customer: str
    launch_price: str
    price_inr: int = Field(gt=0)
    facts: list[str] = Field(min_length=3, max_length=5)


class Forecast(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    percent: int = Field(ge=0, le=100)


class FrozenEvidence:
    """Use attributed launch-day facts without contemporary retrieval or URL exposure."""

    def __init__(self, brief: Brief) -> None:
        self.rows = [Comment(f"c{i}", fact, "") for i, fact in enumerate(brief.facts, 1)]

    def index(self, category: str) -> list[Comment]:
        return self.rows

    def retrieve(self, queries: list[str], *, limit: int = 5) -> list[list[Comment]]:
        return [self.rows[:limit] for _ in queries]

    def close(self) -> None:
        pass


def append_json(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as output:
        output.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


class Replay:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.outputs = {row["key"]: row["output"] for row in read_jsonl(path)}
        self.last_key: str | None = None

    def wrap(self, schema: type[Model], model: Runnable[Messages, Model], label: str) -> Runnable[Messages, Model]:
        occurrences: dict[str, int] = {}

        def invoke(messages: Messages) -> Model:
            inputs = [label, schema.__name__, [(message.type, message.content) for message in messages]]
            fingerprint = json.dumps(inputs, ensure_ascii=False)
            occurrence = occurrences.get(fingerprint, 0)
            occurrences[fingerprint] = occurrence + 1
            if occurrence:
                fingerprint = json.dumps([*inputs, occurrence], ensure_ascii=False)
            key = hashlib.sha256(fingerprint.encode()).hexdigest()
            self.last_key = key
            if key in self.outputs:
                return schema.model_validate(self.outputs[key])
            output = model.invoke(messages)
            payload = output.model_dump()
            append_json(self.path, {"key": key, "output": payload})
            self.outputs[key] = payload
            return output
        return RunnableLambda(invoke)


def run_one(brief: Brief, replay: Replay, *, method: str, enable_fallback: bool) -> int:
    fallback = os.getenv("GEMINI_API_KEY") if enable_fallback else None
    router = GroqRouting(
        live_model(FAST_MODEL), live_model(REASONING_MODEL),
        GeminiProvider(fallback, os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL) if fallback else None,
        monotonic() + 85, GroqBudget(),
    )

    def model(schema: type[Model], *, reasoning: bool = False) -> Runnable[Messages, Model]:
        return replay.wrap(schema, router.structured(schema, reasoning=reasoning), f"{brief.id}:{method}")

    is_us = brief.market == "United States"
    brief_fields = {"id", "price_inr"} if is_us else {"id"}
    if method == "plain":
        STEP_LIMITS["backtest_plain"] = (1000, 220)
        with router.step("backtest_plain"):
            return model(Forecast, reasoning=True).invoke([
                SystemMessage(content=(
                    "Forecast on the information available at launch. Return an integer percent probability "
                    "that this offer gains material commercial adoption and becomes a sustainable product. "
                    "A rapid withdrawal or inability to fulfil demand counts as failure. Ignore any identity "
                    "you infer or later outcomes you remember. Use only these launch-day inputs."
                )),
                HumanMessage(content=brief.model_dump_json(exclude=brief_fields)),
            ]).percent
    from src.api.schemas.product import BiasFlags, PersonaAnswers

    price = {"price_inr": str(brief.price_inr)}
    if is_us:
        amount = re.match(r"USD ([0-9]+(?:\.[0-9]{1,2})?)\b", brief.launch_price)
        assert amount is not None
        price = {"price_usd": amount.group(1)}
    idea = IdeaInput(name=brief.category, description=f"{brief.proposal} Launch market: {brief.market}. "
                     f"Original price: {brief.launch_price}.", target_customer=brief.customer,
                     market=brief.market, category=brief.category, **price)
    result = run_simulation(
        idea, model(PersonaPanel), research=FrozenEvidence(brief), use_persona_pools=True, grounded=True,
        profile_seed=f"launch-backtest:{brief.id}", calibrate=True, step_scope=router.step,
        category_chat=model(SearchPhrase),
        debate_chat=(model(USDebateRound, reasoning=True) | RunnableLambda(USDebateRound.to_debate_round)
                     if is_us else model(DebateRound, reasoning=True)),
        answer_chat=model(PersonaAnswers),
        bias_chat=model(BiasFlags, reasoning=True),
        outlook_chat=model(LaunchOutlook, reasoning=True),
        outlook_brief=brief.model_dump(exclude=brief_fields),

    )
    if result.launch_outlook is None:
        raise TimeoutError("The launch outlook was unavailable; resume this case.")
    return result.launch_outlook.percent


def score(results: dict[tuple[str, str], int], labels: dict[str, int], *, outlook: bool = False,
          prevalence_percent: float | None = None) -> dict:
    expected = {(launch_id, method) for launch_id in labels for method in ("crowd_mind", "plain")}
    if set(results) != expected:
        raise ValueError("Scoring requires one observed forecast per launch and method.")
    if any(type(percent) is not int or not 0 <= percent <= 100 for percent in results.values()):
        raise ValueError("Forecasts must be integer percentages from 0 through 100.")
    if outlook and any(not 5 <= results[launch_id, "crowd_mind"] <= 95 for launch_id in labels):
        raise ValueError("Launch outlook forecasts must be between 5 and 95 percent.")
    if prevalence_percent is None:
        prevalence_percent = 100 * mean(labels.values())
    metrics = {}
    for method, threshold in (("crowd_mind", 50 if outlook else PANEL_BUY_CUTOFF), ("plain", 50), ("majority", 50)):
        predictions = [
            (prevalence_percent if method == "majority" else results[launch_id, method], outcome)
            for launch_id, outcome in labels.items()
        ]
        correct = sum(int(percent >= threshold) == label for percent, label in predictions)
        metrics[method] = {"correct": correct, "total": len(labels), "accuracy": correct / len(labels),
                           "brier": mean((percent / 100 - label)**2 for percent, label in predictions)}
    return metrics


def leave_one_out_probabilities(panel_votes: dict[str, int], labels: dict[str, int]) -> dict[str, float]:
    """Estimate success within each original BUY group from other launches only."""
    groups = {launch_id: votes >= PANEL_BUY_CUTOFF for launch_id, votes in panel_votes.items()}
    probabilities = {}
    for held_out, group in groups.items():
        training = [
            labels[other] for other, other_group in groups.items() if other != held_out and other_group == group
        ]
        probabilities[held_out] = (1 + sum(training)) / (2 + len(training))
    return probabilities


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="JSONL forecast file. Existing forecasts are reused.")
    parser.add_argument("--case", action="append", help="Run only this ID. May be repeated.")
    parser.add_argument("--score-only", action="store_true", help="Score saved forecasts without provider access.")
    parser.add_argument("--calibrate", action="store_true", help="Also score leave-one-out calibration of saved panel votes.")
    parser.add_argument("--gemini-fallback", action="store_true", help="Allow the configured Gemini fallback.")
    parser.add_argument("--dataset", choices=("original", "held-out"), default="original")
    parser.add_argument("--outlook", action="store_true", help="Score new outlooks with a 50%% cutoff.")
    args = parser.parse_args()
    root = DATA / "held_out" if args.dataset == "held-out" else DATA
    if args.dataset == "held-out":
        verify_held_out(root)
    if not args.score_only and not args.outlook:
        parser.error("Live evaluation requires --outlook and a fresh output path.")
    if args.calibrate and args.outlook:
        parser.error("Legacy vote calibration does not apply to outlook probabilities.")
    if args.calibrate and not args.score_only:
        parser.error("--calibrate requires --score-only.")
    briefs = [Brief.model_validate(row) for row in json.loads((root / "briefs.json").read_text())]
    if len(briefs) != 30 or len({row.id for row in briefs}) != 30:
        parser.error("Expected 30 distinct launch briefs.")
    if args.case and not set(args.case) <= {row.id for row in briefs}:
        parser.error("Unknown launch ID.")
    observations = read_jsonl(args.output)
    saved = {(row["id"], row["method"]): row["percent"] for row in observations}
    if args.outlook and any(row.get("protocol") != "outlook-v2" for row in observations):
        parser.error("Outlook evaluation requires a separate output file from legacy panel votes.")
    if len(saved) != len(observations):
        parser.error("Duplicate launch and method in the forecast file.")
    if not args.score_only:
        load_dotenv("src/api/.env")
        if not all(os.getenv(key) for key in ("GROQ_API_KEY", "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN")):
            parser.error("Groq and Upstash credentials are required.")
        logging.basicConfig(level=logging.WARNING)
        replay = Replay(args.output.with_suffix(".checkpoints.jsonl"))
        for brief in briefs:
            if args.case and brief.id not in args.case:
                continue
            for method in ("crowd_mind", "plain"):
                if (brief.id, method) in saved:
                    continue
                for attempt in range(6):
                    replay.last_key = None
                    try:
                        percent = run_one(brief, replay, method=method, enable_fallback=args.gemini_fallback)
                        break
                    except (ModelCapacityError, GeminiRequestError, APIStatusError, TimeoutError) as exc:
                        status = (exc.status_code if isinstance(exc, APIStatusError)
                                  else exc.status if isinstance(exc, GeminiRequestError) else None)
                        if attempt == 5 or status not in (None, 429, 503):
                            raise
                        print(f"{brief.id} {method}: waiting for provider capacity", flush=True)
                        sleep(23)
                    except InvalidPanelOutput:
                        if attempt >= 2:
                            raise
                        # Keep valid checkpoints and redraw the most recent invalid response on validation failure.
                        if replay.last_key is not None:
                            replay.outputs.pop(replay.last_key, None)
                        print(f"{brief.id} {method}: retrying invalid structured output", flush=True)
                row = {"id": brief.id, "method": method, "percent": percent, "protocol": "outlook-v2"}
                append_json(args.output, row)
                saved[brief.id, method] = percent
                print(json.dumps(row), flush=True)
        if args.case:
            return

    key = json.loads((root / "outcomes.json").read_text())
    labels = {row["id"]: row["succeeded"] for row in key}
    if set(labels) != {row.id for row in briefs} or sorted(labels.values()) != [0] * 15 + [1] * 15:
        parser.error("Expected 15 successes and 15 failures with matching launch IDs.")
    metrics = score(saved, labels, outlook=args.outlook)
    if args.outlook:
        metrics["by_market"] = {}
        for market in ("India", "United States"):
            subset = {brief.id: labels[brief.id] for brief in briefs if brief.market == market}
            metrics["by_market"][market] = score(
                {key: value for key, value in saved.items() if key[0] in subset}, subset,
                outlook=True, prevalence_percent=50,
            )
    if args.calibrate:
        votes = {launch_id: saved[launch_id, "crowd_mind"] for launch_id in labels}
        forecasts = leave_one_out_probabilities(votes, labels)
        correct = sum((probability >= 0.5) == labels[launch_id] for launch_id, probability in forecasts.items())
        metrics["crowd_mind_calibrated"] = {
            "correct": correct, "total": len(labels), "accuracy": correct / len(labels),
            "brier": mean((probability - labels[launch_id])**2 for launch_id, probability in forecasts.items()),
        }
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
