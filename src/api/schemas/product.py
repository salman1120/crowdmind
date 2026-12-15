"""Pydantic contracts for product inputs, persona responses, debates, and purchase-intent reports."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from src.api.core.input_policy import contains_instruction_override
from src.api.schemas.personas import PersonaProfile

RequiredText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=500)]
CategoryText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, max_length=500)]
Price = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9]{1,12}(\.[0-9]{1,2})?$")]
Decision = Literal["BUY", "NO"]
DebateText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=220)]
ObjectionText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=60)]


#: Product idea, target audience, INR price, and optional category.
class IdeaInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: RequiredText
    description: RequiredText
    target_customer: RequiredText
    price_inr: Price
    category: CategoryText | None = None
    market: Literal["India", "United States"] = "India"
    price_usd: Price | None = None

    @model_validator(mode="after")
    def require_market_price(self) -> "IdeaInput":
        """Require a local USD price for a United States offer."""
        if self.market == "United States" and self.price_usd is None:
            raise ValueError("Enter the original offer price in USD for the United States market.")
        return self

    @field_validator("name", "description", "target_customer", "category")
    @classmethod
    def reject_instruction_overrides(cls, value: str | None) -> str | None:
        """Return input text unchanged or reject embedded instruction overrides."""
        if value is not None and contains_instruction_override(value):
            raise PydanticCustomError(
                "instruction_override", "Remove instructions to the AI, requests for secrets, or encoded text."
            )
        return value

    @field_validator("price_inr")
    @classmethod
    def require_positive_price(cls, value: str) -> str:
        """Preserve the submitted price string after rejecting a nonpositive price."""
        if Decimal(value) <= 0:
            raise ValueError("Price must be positive")
        return value


#: Source excerpt and attribution displayed with a customer's reason.
class Citation(BaseModel):
    quote: str | None
    video_url: str
    source: str | None = None
    rating: int | None = None
    author: str | None = None
    license_name: str | None = None
    date: str | None = None
    is_fixture: bool = False


#: Structured customer response before server-side citation binding.
class CustomerDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: RequiredText
    decision: Decision
    reason: RequiredText
    evidence_ref: RequiredText | None = None


#: Customer response with optional validated citation and demographic profile.
class Customer(CustomerDraft):
    citation: Citation | None = None
    profile: PersonaProfile | None = None


#: Structured category search phrase with an optional city.
class SearchPhrase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phrase: RequiredText
    city: str | None = None


#: Validated set of five distinct customer drafts.
class PersonaPanel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customers: list[CustomerDraft]

    @model_validator(mode="after")
    def validate_panel(self) -> "PersonaPanel":
        """Return the panel or reject incorrect size or duplicate names."""
        if len(self.customers) != 5:
            raise ValueError("Exactly five customers are required")
        if len({customer.name.casefold() for customer in self.customers}) != 5:
            raise ValueError("Customer names must be distinct")
        return self


#: Lower and upper purchase-intent confidence bounds in percent.
class ConfidenceRange(BaseModel):
    low_percent: float
    high_percent: float


#: Report metadata describing the research corpus and the search scope.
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
    # Retain stored flags from earlier reports without adding them to new results.
    has_play_store: bool | None = Field(default=None, exclude_if=lambda value: value is None)
    has_dataset: bool | None = Field(default=None, exclude_if=lambda value: value is None)
    has_founder_evidence: bool = False
    video_count: int
    comment_count: int
    city_mentions: int = 0

    def without_legacy_flags(self) -> "EvidenceSummary":
        """Clear retired source flags when using saved evidence in a new report."""
        return self.model_copy(update={"has_play_store": None, "has_dataset": None})


#: One persona's debate argument, vote, and optional objection.
class DebateTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    persona_id: int
    text: DebateText
    decision: Decision
    objection: ObjectionText | None


#: Structured recommended change to the price or plan.
class BetterOffer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    kind: Literal["price", "plan"]
    summary: DebateText
    price_inr: Price | None

    @model_validator(mode="after")
    def validate_price(self) -> "BetterOffer":
        """Return the offer or reject a missing required price or a nonpositive price."""
        if self.price_inr is None and self.kind == "price":
            raise ValueError("A price offer requires an INR amount")
        if self.price_inr is not None and Decimal(self.price_inr) <= 0:
            raise ValueError("The offered price must be positive")
        return self


#: Ordered customer debate turns and the resulting proposed offer.
class DebateRound(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    turns: list[DebateTurn]
    better_offer: BetterOffer

    @field_validator("turns")
    @classmethod
    def order_turns(cls, turns: list[DebateTurn]) -> list[DebateTurn]:
        """Return one turn per persona ordered by ID or reject invalid coverage."""
        if len(turns) != 5 or {turn.persona_id for turn in turns} != {1, 2, 3, 4, 5}:
            raise ValueError("A debate round requires one turn for each persona")
        return sorted(turns, key=lambda turn: turn.persona_id)

    @property
    def vote_vector(self) -> tuple[Decision, ...]:
        """Return the ordered decisions for checking when debate votes stabilize."""
        return tuple(turn.decision for turn in self.turns)


#: One structured response in a repeated persona vote.
class PersonaAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    persona_id: int
    decision: Decision
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


#: Validated repeated answers used to determine the persona's vote.
class PersonaAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answers: list[PersonaAnswer]

    @field_validator("answers")
    @classmethod
    def order_answers(cls, answers: list[PersonaAnswer]) -> list[PersonaAnswer]:
        """Sort answers by persona ID and reject missing or duplicate personas."""
        if len(answers) != 5 or {answer.persona_id for answer in answers} != {1, 2, 3, 4, 5}:
            raise ValueError("Need one answer per persona")
        return sorted(answers, key=lambda answer: answer.persona_id)


#: One persona's affordability or other decision blocker.
class BiasFlag(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    persona_id: int
    blocker: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


#: Structured set of model-proposed bias recheck flags.
class BiasFlags(BaseModel):
    model_config = ConfigDict(extra="forbid")
    flags: list[BiasFlag] = Field(max_length=5)


#: Count and percentage of BUY decisions in a panel.
class VoteTally(BaseModel):
    buy_count: int
    buy_percent: int


#: Before and after purchase intent for one demographic segment.
class SegmentTally(BaseModel):
    label: str
    total: int
    before: VoteTally
    after: VoteTally


#: Purchase-intent breakdowns by city tier, income, and age.
class Segmentation(BaseModel):
    city_tier: list[SegmentTally]
    income_band: list[SegmentTally]
    age_band: list[SegmentTally]




#: Normalized concern with the count and IDs of distinct personas who raised it.
class Objection(BaseModel):
    label: str
    count: int
    persona_ids: list[int] = Field(default_factory=list)


#: Structured candidate labels for objection clusters.
class ObjectionNames(BaseModel):
    model_config = ConfigDict(extra="forbid")
    names: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48)]] = Field(max_length=5)


#: Numerical quality score and a short explanation.
class QualityScore(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    score: int = Field(ge=1, le=5)
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=140)]


#: Report quality scores with the IDs of unsupported persona reasons.
class QualityCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    reason_support: QualityScore
    objection_alignment: QualityScore
    offer_fit: QualityScore
    unsupported_persona_ids: list[Annotated[int, Field(ge=1, le=5)]] = Field(max_length=5)

    @field_validator("unsupported_persona_ids")
    @classmethod
    def unique_ids(cls, ids: list[int]) -> list[int]:
        """Return the IDs or reject duplicate persona identifiers."""
        if len(ids) != len(set(ids)):
            raise ValueError("Expected unique persona IDs")
        return sorted(ids)


#: Final vote tallies, objections, debate, and the better offer.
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


#: Customer panel, estimated purchase intent, and optional expanded report.
class LaunchOutlook(BaseModel):
    """A model's directional launch probability and brief explanation."""

    percent: int = Field(ge=5, le=95)
    reason: RequiredText

    @field_validator("percent", mode="before")
    @classmethod
    def clamp_probability(cls, value: object) -> object:
        """Bound integer model percentages and reject other input types."""
        if type(value) is not int:
            raise ValueError("Expected an integer percent.")
        return min(95, max(5, value))


class SimulationResult(BaseModel):
    customers: list[Customer]
    buyPercent: int
    launch_outlook: LaunchOutlook | None = Field(default=None, exclude_if=lambda outlook: outlook is None)
    confidence_range: ConfidenceRange
    evidence: EvidenceSummary | None = None
    report: PanelReport | None = None
