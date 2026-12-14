"""Sample illustrative persona profiles and market budgets from documented aggregates."""

import json
from functools import lru_cache
from pathlib import Path
from random import Random

from src.api.schemas.personas import PersonaProfile


@lru_cache(maxsize=1)
def demographic_data() -> dict:
    """Read and cache the bundled demographic sampling table."""
    return json.loads(Path(__file__).parent.parent.joinpath("data").joinpath("india_personas.json").read_text())


def weighted(rng: Random, rows: list[dict]) -> dict:
    """Draw one row using the supplied random generator and row weights."""
    return rng.choices(rows, weights=[row["weight"] for row in rows], k=1)[0]


def sample_profiles(seed: str, count: int) -> list[PersonaProfile]:
    """Generate a seeded list of demographic profiles for the customer panel."""
    data = demographic_data()
    income = data["income_model"]
    rng = Random(seed)
    profiles = []
    budget_model = data["purchase_budget_model"]
    budget_rng = Random(f"{seed}:offer-budget")
    for _ in range(count):
        age = weighted(rng, data["age"]["rows"])
        work = weighted(rng, data["work"]["rows"])
        earnings = data["earnings"][work["earnings"]]
        amount = earnings["amount_inr"]
        if earnings["period"] == "workday":
            amount *= income["casual_workdays_per_month"]
        sampled_income = amount * rng.choices(income["multipliers"], weights=income["weights"], k=1)[0]
        unit = income["upper_rounding_inr"]
        lower = int(sampled_income // unit) * unit
        share = budget_rng.choices(budget_model["income_shares"], weights=budget_model["weights"], k=1)[0]
        rounding = budget_model["rounding_inr"]
        budget = int(sampled_income * share // rounding) * rounding
        profiles.append(PersonaProfile(
            age=rng.randint(age["low"], age["high"]), age_band=f'{age["low"]}–{age["high"]}',
            income_min_inr=lower, income_max_inr=lower + unit,
            city_tier=weighted(rng, data["city"]["rows"])["label"],
            work_status=work["label"], occupation=weighted(rng, data["occupation"]["rows"])["label"], budget_inr=budget,
        ))
    return profiles


@lru_cache(maxsize=1)
def us_income_bands() -> tuple[tuple[int, int], ...]:
    """Read the bundled U.S. Census household-income bands."""
    data = json.loads(Path(__file__).parent.parent.joinpath("data", "us_personas.json").read_text())
    return tuple((low, high) for low, high in data["annual_income_bands_usd"])


def sample_us_budgets(seed: str, count: int) -> list[tuple[int, int, int]]:
    """Return monthly USD household income bands and illustrative spare-money budgets."""
    rng = Random(f"{seed}:us-budget")
    model = demographic_data()["purchase_budget_model"]
    budgets = []
    for _ in range(count):
        low, high = rng.choice(us_income_bands())
        amount = rng.randint(low, high)
        share = rng.choices(model["income_shares"], weights=model["weights"], k=1)[0]
        budgets.append((low // 12, high // 12, int(amount * share / 12)))
    return budgets
