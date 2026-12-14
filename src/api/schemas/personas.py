"""Seeded customer demographic and budget profile."""

from pydantic import BaseModel


#: Seeded demographic attributes and optional spending budget.
class PersonaProfile(BaseModel):
    age: int
    age_band: str
    income_min_inr: int
    income_max_inr: int
    city_tier: str
    work_status: str
    occupation: str
    budget_inr: int | None = None
    income_min_usd: int | None = None
    income_max_usd: int | None = None
    budget_usd: int | None = None
