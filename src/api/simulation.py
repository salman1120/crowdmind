from datetime import datetime
from decimal import Decimal
from math import sqrt
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator, model_validator

RequiredText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=500)]
CategoryText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, max_length=500)]
Price = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9]{1,12}(\.[0-9]{1,2})?$")]


class IdeaInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: RequiredText
    description: RequiredText
    target_customer: RequiredText
    price_inr: Price
    category: CategoryText | None = None

    @field_validator("price_inr")
    @classmethod
    def require_positive_price(cls, value: str) -> str:
        if Decimal(value) <= 0:
            raise ValueError("Price must be positive")
        return value


class Citation(BaseModel):
    quote: str
    video_url: str
    is_fixture: bool = False
    source_expires_at: datetime | None = None


class CustomerDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: RequiredText
    decision: Literal["BUY", "NO"]
    reason: RequiredText
    evidence_ref: RequiredText | None = None


class Customer(CustomerDraft):
    citation: Citation | None = None


class SearchPhrase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phrase: RequiredText
    city: str | None = None


class PersonaPanel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customers: list[CustomerDraft]

    @model_validator(mode="after")
    def validate_panel(self) -> "PersonaPanel":
        if len(self.customers) != 5:
            raise ValueError("Exactly five customers are required")
        if len({customer.name.casefold() for customer in self.customers}) != 5:
            raise ValueError("Customer names must be distinct")
        return self


class ConfidenceRange(BaseModel):
    low_percent: float
    high_percent: float


class EvidenceSummary(BaseModel):
    search_phrase: str
    city: str | None = None
    city_search_used: bool = False
    video_count: int
    comment_count: int
    city_mentions: int = 0


class SimulationResult(BaseModel):
    customers: list[Customer]
    buyPercent: int
    confidence_range: ConfidenceRange
    evidence: EvidenceSummary | None = None


def wilson_confidence_range(buyers: int, total: int) -> ConfidenceRange:
    """Return the two-sided 95% Wilson score range in percentage points."""
    if total <= 0 or not 0 <= buyers <= total:
        raise ValueError("Expected a positive total and a valid buyer count")

    z = 1.959963984540054
    proportion = buyers / total
    z_squared = z * z
    denominator = 1 + z_squared / total
    center = (proportion + z_squared / (2 * total)) / denominator
    margin = z * sqrt(
        proportion * (1 - proportion) / total + z_squared / (4 * total**2)
    ) / denominator
    return ConfidenceRange(
        low_percent=round(100 * max(0.0, center - margin), 2),
        high_percent=round(100 * min(1.0, center + margin), 2),
    )


def mock_panel(price: Decimal) -> PersonaPanel:
    budgets = (
        ("Anika", 500, "price"),
        ("Dev", 1000, "convenience"),
        ("Leena", 1800, "quality"),
        ("Ravi", 2000, "flexibility"),
        ("Sara", 3000, "reliability"),
    )
    return PersonaPanel(customers=[
        CustomerDraft(
            name=name,
            decision="BUY" if price <= budget else "NO",
            reason=(
                f"The offer {'fits' if price <= budget else 'exceeds'} my ₹{budget} budget. "
                f"My main consideration is {priority}."
            ),
        )
        for name, budget, priority in budgets
    ])
