from collections import defaultdict
from decimal import Decimal
from math import sqrt
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from pydantic_core import PydanticCustomError

from src.api.simulation.demographics import PersonaProfile
from src.api.core.input_policy import contains_instruction_override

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
            raise PydanticCustomError(
                "instruction_override", "Remove instructions to the AI, requests for secrets, or encoded text."
            )
        return value

    @field_validator("price_inr")
    @classmethod
    def require_positive_price(cls, value: str) -> str:
        if Decimal(value) <= 0:
            raise ValueError("Price must be positive")
        return value


class Citation(BaseModel):
    quote: str | None
    video_url: str
    source: str | None = None
    rating: int | None = None
    author: str | None = None
    license_name: str | None = None
    date: str | None = None
    is_fixture: bool = False


class CustomerDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: RequiredText
    decision: Decision
    reason: RequiredText
    evidence_ref: RequiredText | None = None


class Customer(CustomerDraft):
    citation: Citation | None = None
    profile: PersonaProfile | None = None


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
    from_cache: Literal["exact", "semantic"] | None = Field(default=None, exclude_if=lambda value: value is None)
    city: str | None = None
    city_search_used: bool = False
    has_hacker_news: bool = False
    has_app_store: bool = False
    has_stack_exchange: bool = False
    has_bluesky: bool = False
    has_mastodon: bool = False
    has_play_store: bool = False
    has_dataset: bool = False
    has_founder_evidence: bool = False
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


class PersonaAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    persona_id: int
    decision: Decision
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class PersonaAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answers: list[PersonaAnswer]

    @field_validator("answers")
    @classmethod
    def order_answers(cls, answers: list[PersonaAnswer]) -> list[PersonaAnswer]:
        if len(answers) != 5 or {answer.persona_id for answer in answers} != {1, 2, 3, 4, 5}:
            raise ValueError("Need one answer per persona")
        return sorted(answers, key=lambda answer: answer.persona_id)


class BiasFlag(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    persona_id: int
    blocker: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class BiasFlags(BaseModel):
    model_config = ConfigDict(extra="forbid")
    flags: list[BiasFlag] = Field(max_length=5)


class VoteTally(BaseModel):
    buy_count: int
    buy_percent: int


class SegmentTally(BaseModel):
    label: str
    total: int
    before: VoteTally
    after: VoteTally


class Segmentation(BaseModel):
    city_tier: list[SegmentTally]
    income_band: list[SegmentTally]
    age_band: list[SegmentTally]


def segment_votes(customers: list[Customer], final_votes: list[Decision]) -> Segmentation | None:
    groups: dict[str, dict[str, list[tuple[Decision, Decision]]]] = {
        "city_tier": defaultdict(list), "income_band": defaultdict(list), "age_band": defaultdict(list),
    }
    for customer, final_vote in zip(customers, final_votes, strict=True):
        profile = customer.profile
        if profile is None:
            continue
        labels = {
            "city_tier": profile.city_tier,
            "income_band": f"₹{profile.income_min_inr:,}–₹{profile.income_max_inr:,}/month",
            "age_band": profile.age_band,
        }
        for field, label in labels.items():
            groups[field][label].append((customer.decision, final_vote))
    if not groups["city_tier"]:
        return None

    def tally(votes: list[tuple[Decision, Decision]], position: int) -> VoteTally:
        buyers = sum(vote[position] == "BUY" for vote in votes)
        return VoteTally(buy_count=buyers, buy_percent=round(100 * buyers / len(votes)))

    return Segmentation(**{
        field: [SegmentTally(label=label, total=len(votes), before=tally(votes, 0), after=tally(votes, 1))
                for label, votes in labels.items()]
        for field, labels in groups.items()
    })


class Objection(BaseModel):
    label: str
    count: int
    persona_ids: list[int] = Field(default_factory=list)


class ObjectionNames(BaseModel):
    model_config = ConfigDict(extra="forbid")
    names: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48)]] = Field(max_length=5)


class QualityScore(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    score: int = Field(ge=1, le=5)
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=140)]


class QualityCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    reason_support: QualityScore
    objection_alignment: QualityScore
    offer_fit: QualityScore
    unsupported_persona_ids: list[Annotated[int, Field(ge=1, le=5)]] = Field(max_length=5)

    @field_validator("unsupported_persona_ids")
    @classmethod
    def unique_ids(cls, ids: list[int]) -> list[int]:
        if len(ids) != len(set(ids)):
            raise ValueError("Expected unique persona IDs")
        return sorted(ids)


class PanelReport(BaseModel):
    before: VoteTally
    after: VoteTally
    initial_votes: list[Decision]
    objections: list[Objection]
    better_offer: BetterOffer
    debate: list[DebateRound]
    stop_reason: Literal["stable_votes", "round_cap"]
    bias_flags: list[BiasFlag] | None = None
    segmentation: Segmentation | None = None
    quality_check: QualityCheck | None = None


class SimulationResult(BaseModel):
    customers: list[Customer]
    buyPercent: int
    confidence_range: ConfidenceRange
    evidence: EvidenceSummary | None = None
    report: PanelReport | None = None


def build_result(
    customers: list[Customer], rounds: list[DebateRound], evidence: EvidenceSummary | None,
    *, bias_flags: list[BiasFlag] | None = None,
) -> SimulationResult:
    initial_votes = [customer.decision for customer in customers]
    before = initial_votes.count("BUY")
    final = rounds[-1]
    reversed_votes = {flag.persona_id for flag in bias_flags or []}
    final_votes: list[Decision] = [
        "NO" if turn.persona_id in reversed_votes else turn.decision for turn in final.turns
    ]
    after = final_votes.count("BUY")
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
        Objection(label=labels[key], count=len(raised_by[key]), persona_ids=sorted(raised_by[key]))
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
        bias_flags=bias_flags,
        segmentation=segment_votes(customers, final_votes),
    )
    return SimulationResult(
        customers=[
            customer.model_copy(update={"decision": decision})
            for customer, decision in zip(customers, final_votes, strict=True)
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


def mock_panel(price: Decimal, profiles: list[PersonaProfile] | None = None) -> PersonaPanel:
    budgets: tuple[tuple[str, int, str], ...] = (
        ("Anika", 500, "price"),
        ("Dev", 1000, "convenience"),
        ("Leena", 1800, "quality"),
        ("Ravi", 2000, "flexibility"),
        ("Sara", 3000, "reliability"),
    )
    if profiles is not None:
        budgets = tuple(
            (name, profile.budget_inr if profile.budget_inr is not None else budget, priority)
            for (name, budget, priority), profile in zip(budgets, profiles, strict=True)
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
