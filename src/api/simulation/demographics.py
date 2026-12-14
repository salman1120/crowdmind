"""Sample illustrative Indian persona profiles from documented aggregate statistics."""

import json
from functools import lru_cache
from pathlib import Path
from random import Random

from pydantic import BaseModel


class PersonaProfile(BaseModel):
    age: int
    age_band: str
    income_min_inr: int
    income_max_inr: int
    city_tier: str
    work_status: str
    occupation: str
    budget_inr: int | None = None


@lru_cache(maxsize=1)
def demographic_data() -> dict:
    return json.loads(Path(__file__).parent.parent.joinpath("data").joinpath("india_personas.json").read_text())


def weighted(rng: Random, rows: list[dict]) -> dict:
    return rng.choices(rows, weights=[row["weight"] for row in rows], k=1)[0]


def sample_profiles(seed: str, count: int) -> list[PersonaProfile]:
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
