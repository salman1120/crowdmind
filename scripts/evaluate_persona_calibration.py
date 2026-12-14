"""Compare the baseline and calibrated panels on fixed synthetic evidence with live Groq."""

import argparse
import json
import logging
import os
from time import monotonic, sleep

from dotenv import load_dotenv
from groq import APIStatusError

from src.api.providers.groq_budget import GroqBudget, ModelCapacityError
from src.api.providers.groq_routing import FAST_MODEL, REASONING_MODEL, GroqRouting
from src.api.schemas.evidence import Comment
from src.api.research.evidence import MockResearch
from src.api.schemas.product import BiasFlags, DebateRound, IdeaInput, PersonaAnswers, PersonaPanel
from src.api.simulation.simulation_graph import live_model, run_simulation

CASES = {
    "lunch": ("Weekday lunch subscription", "Vegetarian weekday lunch delivery with a pause option.",
              "Office workers", "1099", (
                  "I save time by ordering office lunch, but deliveries that miss my break are useless.",
                  "A subscription is worth paying for when I can pause it on work-from-home days.",
                  "Reliable portion sizes matter when I order the same lunch throughout the week.",
                  "I would try it after seeing the weekly menu and the delivery area.",
                  "Paying in advance makes sense only if missed meals are credited automatically.",
              )),
    "fitness": ("Ten-minute workout app", "Short home workouts and weekly progress charts.",
                "Busy adults", "299", (
                    "Short sessions are realistic, and I prefer exercising at home without equipment.",
                    "I tried free workout videos first, but I still wanted a predictable training plan.",
                    "Progress charts help when the program tracks strength over more than one week.",
                    "A monthly plan works only if I can cancel when my travel schedule changes.",
                    "I would trust a fitness app more if it explained safer alternatives for beginners.",
                )),
    "course": ("Weekend Excel short course", "Six live weekend sessions with exercises and instructor feedback.",
               "Students and early-career workers", "1799", (
                   "I paid for a practical course once because the instructor marked my exercises.",
                   "There are free Excel videos, so I need projects to justify paying for another course.",
                   "Live weekend sessions clash with my shifts unless recordings come with the price.",
                   "A sample lesson makes it easier to judge whether the course covers my skill level.",
                   "I want a clear refund policy if the instructor stops giving useful feedback.",
               )),
    "finance": ("Simple budgeting app", "Manual expense tracking and a monthly spending summary.",
                "Young salaried workers", "199", (
                    "Manual expense entry is fine if adding a transaction is quicker than opening a spreadsheet.",
                    "I would pay for clear categories, but bank access is a deal-breaker for me.",
                    "An export matters because I want access to my budget after cancelling.",
                    "I stopped using a budgeting app when the promised monthly report kept arriving late.",
                    "A clear privacy policy makes me more comfortable entering personal expenses.",
                )),
    "beauty": ("Fragrance-free sunscreen", "A 50 ml fragrance-free sunscreen sold online.",
               "Adults who want a daily sunscreen", "349", (
                   "I prefer fragrance-free sunscreen because heavily scented products bother my skin.",
                   "At this size I compare price per millilitre, because daily use goes through it quickly.",
                   "I need to know the protection rating before switching from a product that works.",
                   "A smooth finish matters because visible residue makes me stop using sunscreen.",
                   "I am willing to try a new brand if the seller lists the ingredients and returns policy.",
               )),
}


class FixedResearch(MockResearch):
    def __init__(self, excerpts: tuple[str, ...]) -> None:
        self.fixed = [Comment(f"c{i}", text, "", is_fixture=True) for i, text in enumerate(excerpts, 1)]

    def index(self, category: str) -> list[Comment]:
        return self.fixed

    def retrieve(self, queries: list[str], *, limit: int = 5) -> list[list[Comment]]:
        return [self.fixed[:limit] for _ in queries]

    def close(self) -> None:
        pass


def measure(case: str, calibrated: bool) -> dict:
    name, description, customer, price, excerpts = CASES[case]
    idea = IdeaInput(name=name, description=description, target_customer=customer, price_inr=price, category=case)
    for attempt in range(4):
        started = monotonic()
        provider = GroqRouting(live_model(FAST_MODEL), live_model(REASONING_MODEL), None, started + 85, GroqBudget())
        try:
            result = run_simulation(
                idea, provider.structured(PersonaPanel), research=FixedResearch(excerpts),
                grounded=True, use_persona_pools=True, calibrate=calibrated, profile_seed=f"calibration:{case}",
                debate_chat=provider.structured(DebateRound, reasoning=True),
                answer_chat=provider.structured(PersonaAnswers),
                bias_chat=provider.structured(BiasFlags, reasoning=True), step_scope=provider.step,
            )
        except (ModelCapacityError, APIStatusError) as exc:
            if attempt == 3 or isinstance(exc, APIStatusError) and exc.status_code != 429:
                raise
            print(f"Wait for Groq capacity on {case}", flush=True)
            sleep(61)
            continue
        assert result.report is not None
        return {
            "case": case, "calibrated": calibrated, "initial_percent": result.report.before.buy_percent,
            "buy_percent": result.buyPercent, "bias_flags": (
                len(result.report.bias_flags) if result.report.bias_flags is not None else None
            ), "seconds": round(monotonic() - started, 2),
        }
    raise AssertionError("Unreachable")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, action="append")
    parser.add_argument("--variant", choices=("baseline", "calibrated"))
    args = parser.parse_args()
    load_dotenv("src/api/.env")
    if not os.getenv("GROQ_API_KEY") or not os.getenv("UPSTASH_REDIS_REST_URL"):
        parser.exit(1, "Groq and Upstash credentials are required.\n")
    logging.basicConfig(level=logging.WARNING)
    variants = [args.variant == "calibrated"] if args.variant else [False, True]
    for case in args.case or CASES:
        for calibrated in variants:
            print(json.dumps(measure(case, calibrated)), flush=True)


if __name__ == "__main__":
    main()
