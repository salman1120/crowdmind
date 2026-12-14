"""Private evidence snapshots and comparison of an original and revised offer."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from src.api.simulation.demographics import PersonaProfile
from src.api.core.input_policy import contains_instruction_override
from src.api.research.evidence import Comment, clean_text
from src.api.schemas.product import Decision, EvidenceSummary, IdeaInput, SimulationResult, VoteTally


class OfferEvidence(BaseModel):
    summary: EvidenceSummary
    evidence: list[Comment]
    pools: list[list[Comment]]
    citations: list[Comment]


class OfferPersona(BaseModel):
    name: str
    profile: PersonaProfile


class SavedOfferEvidence(BaseModel):
    captured_at: datetime
    evidence: OfferEvidence


class OfferReplay(SavedOfferEvidence):
    parent_id: UUID
    personas: list[OfferPersona]


class VoteChange(BaseModel):
    name: str
    original: Decision
    revised: Decision
    original_reason: str
    revised_reason: str


class OfferComparison(BaseModel):
    original_before: VoteTally
    original_after: VoteTally
    changes: list[VoteChange]


def revised_idea(idea: IdeaInput, original: SimulationResult) -> IdeaInput:
    assert original.report is not None
    offer = original.report.better_offer
    terms = clean_text(offer.summary)
    if not terms or contains_instruction_override(terms):
        raise ValueError("The suggested offer cannot be tested.")
    # Put the change first so it survives the debate prompt's context limit.
    description = f"Test offer: {terms}. Product context: {idea.description}"[:500]
    return idea.model_copy(update={"description": description, "price_inr": offer.price_inr or idea.price_inr})


def compare_offers(original: SimulationResult, revised: SimulationResult) -> OfferComparison | None:
    before, after = original.report, revised.report
    if before is None or after is None or len(original.customers) != len(revised.customers):
        return None

    def explanation(result: SimulationResult, position: int) -> str:
        assert result.report is not None
        for flag in result.report.bias_flags or []:
            if flag.persona_id == position:
                return flag.blocker
        return result.report.debate[-1].turns[position - 1].text

    changes = [
        VoteChange(name=customer.name, original=customer.decision, revised=updated.decision,
                   original_reason=explanation(original, i), revised_reason=explanation(revised, i))
        for i, (customer, updated) in enumerate(zip(original.customers, revised.customers, strict=True), 1)
        if customer.decision != updated.decision
    ]
    return OfferComparison(original_before=before.before, original_after=before.after, changes=changes)
