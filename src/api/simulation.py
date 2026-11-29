from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from math import sqrt
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator, model_validator

from .input_policy import contains_instruction_override

RequiredText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=500)]
CategoryText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, max_length=500)]
Price = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9]{1,12}(\.[0-9]{1,2})?$")]
Decision = Literal["BUY", "NO"]
DebateText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=220)]
ObjectionText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=60)]


class IdeaInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: RequiredText
    description: RequiredText
    target_customer: RequiredText
    price_inr: Price
    category: CategoryText | None = None

    @field_validator("name", "description", "target_customer", "category")
    @classmethod
    def reject_instruction_overrides(cls, value: str | None) -> str | None:
        if value is not None and contains_instruction_override(value):
            raise ValueError("Describe the product or customer without model instructions")
        return value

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
    decision: Decision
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


class DebateTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    persona_id: int
    text: DebateText
    decision: Decision
    objection: ObjectionText | None


class BetterOffer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    kind: Literal["price", "plan"]
    summary: DebateText
    price_inr: Price | None

    @model_validator(mode="after")
    def validate_price(self) -> "BetterOffer":
        if self.price_inr is None and self.kind == "price":
            raise ValueError("A price offer requires an INR amount")
        if self.price_inr is not None and Decimal(self.price_inr) <= 0:
            raise ValueError("The offered price must be positive")
        return self


class DebateRound(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    turns: list[DebateTurn]
    better_offer: BetterOffer

    @field_validator("turns")
    @classmethod
    def order_turns(cls, turns: list[DebateTurn]) -> list[DebateTurn]:
        if len(turns) != 5 or {turn.persona_id for turn in turns} != {1, 2, 3, 4, 5}:
            raise ValueError("A debate round requires one turn for each persona")
        return sorted(turns, key=lambda turn: turn.persona_id)

    @property
    def vote_vector(self) -> tuple[Decision, ...]:
        return tuple(turn.decision for turn in self.turns)


class VoteTally(BaseModel):
    buy_count: int
    buy_percent: int


class Objection(BaseModel):
    label: str
    count: int


class PanelReport(BaseModel):
    before: VoteTally
    after: VoteTally
    initial_votes: list[Decision]
    objections: list[Objection]
    better_offer: BetterOffer
    debate: list[DebateRound]
    stop_reason: Literal["stable_votes", "round_cap"]


class SimulationResult(BaseModel):
    customers: list[Customer]
    buyPercent: int
    confidence_range: ConfidenceRange
    evidence: EvidenceSummary | None = None
    report: PanelReport | None = None


def build_result(
    customers: list[Customer], rounds: list[DebateRound], evidence: EvidenceSummary | None,
) -> SimulationResult:
    initial_votes = [customer.decision for customer in customers]
    before = initial_votes.count("BUY")
    final = rounds[-1]
    after = sum(turn.decision == "BUY" for turn in final.turns)
    panel_size = len(customers)

    labels: dict[str, str] = {}
    raised_by: dict[str, set[int]] = defaultdict(set)
    for debate_round in rounds:
        for turn in debate_round.turns:
            if turn.objection is not None:
                label = " ".join(turn.objection.split())
                key = label.casefold()
                labels.setdefault(key, label)
                raised_by[key].add(turn.persona_id)
    objections = [
        Objection(label=labels[key], count=len(raised_by[key]))
        for key in sorted(raised_by, key=lambda key: (-len(raised_by[key]), key))
    ]
    stable = rounds[-2].vote_vector == final.vote_vector
    report = PanelReport(
        before=VoteTally(buy_count=before, buy_percent=100 * before // panel_size),
        after=VoteTally(buy_count=after, buy_percent=100 * after // panel_size),
        initial_votes=initial_votes,
        objections=objections,
        better_offer=final.better_offer,
        debate=rounds,
        stop_reason="stable_votes" if stable else "round_cap",
    )
    return SimulationResult(
        customers=[
            customer.model_copy(update={"decision": turn.decision})
            for customer, turn in zip(customers, final.turns, strict=True)
        ],
        buyPercent=report.after.buy_percent,
        confidence_range=wilson_confidence_range(after, panel_size),
        evidence=evidence,
        report=report,
    )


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
