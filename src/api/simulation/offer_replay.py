"""Replay and compare original and revised product offers."""

import re
from decimal import Decimal

from src.api.core.input_policy import contains_instruction_override
from src.api.research.evidence import clean_text
from src.api.schemas.offers import OfferComparison, VoteChange
from src.api.schemas.product import BetterOffer, DebateRound, IdeaInput, SimulationResult
from src.api.simulation.results import segment_votes


def revised_idea(idea: IdeaInput, original: SimulationResult) -> IdeaInput:
    """Build new idea input from the submitted idea and the report's recommended offer."""
    assert original.report is not None
    offer = original.report.better_offer
    description = idea.description
    if offer.kind == "plan":
        terms = clean_text(offer.summary)
        if not terms or contains_instruction_override(terms):
            raise ValueError("The suggested offer cannot be tested.")
        # Put plan changes first so they survive the debate prompt's context limit.
        description = f"Test offer: {terms}. Product context: {idea.description}"[:500]
    return idea.model_copy(update={
        "description": description, "price_inr": None, "price_usd": None,
        idea.price_field: (offer.price_usd if idea.currency == "USD" else offer.price_inr) or idea.price,
    })


LEGACY_RUPEES = re.compile(r"(?:₹|\bINR\b|\bRs\.?)\s*([0-9][0-9,]{0,15}(?:\.[0-9]{1,2})?)(?![0-9,])", re.IGNORECASE)


def local_offer(offer: BetterOffer, price_inr: str | None, price_usd: str | None) -> BetterOffer:
    """Convert a saved USD run's historic offer using its original pair of prices."""
    if price_inr is None or price_usd is None or offer.price_usd is not None:
        return offer
    rate = Decimal(price_usd) / Decimal(price_inr)

    def dollars(amount: str) -> str:
        return f"{max(Decimal('0.01'), (Decimal(amount) * rate).quantize(Decimal('0.01'))):.2f}"

    amount = dollars(offer.price_inr) if offer.price_inr else None
    if amount is not None and Decimal(amount) >= Decimal("1000000000000"):
        return offer
    summary = LEGACY_RUPEES.sub(lambda match: "$" + dollars(match[1].replace(",", "")), offer.summary)
    return BetterOffer(kind=offer.kind, summary=summary[:220], price_usd=amount)


def local_rounds(rounds: list[DebateRound], price_inr: str | None, price_usd: str | None) -> list[DebateRound]:
    """Normalize earlier rounds before continuing or displaying a historical USD run."""
    if price_inr is None or price_usd is None:
        return rounds
    return [
        round_.model_copy(update={"better_offer": local_offer(round_.better_offer, price_inr, price_usd)})
        for round_ in rounds
    ]


def local_result(result: SimulationResult, price_inr: str | None, price_usd: str | None) -> SimulationResult:
    """Read historic better offers in their run's currency without rewriting saved evidence."""
    if result.report is not None and price_inr is not None and price_usd is not None:
        report = result.report
        report.better_offer = local_offer(report.better_offer, price_inr, price_usd)
        report.debate = local_rounds(report.debate, price_inr, price_usd)
        if report.segmentation is not None and len(report.initial_votes) == len(result.customers) and any(
                customer.profile and customer.profile.income_min_usd is not None for customer in result.customers):
            initial = [
                customer.model_copy(update={"decision": vote})
                for customer, vote in zip(result.customers, report.initial_votes, strict=True)
            ]
            report.segmentation = segment_votes(initial, [customer.decision for customer in result.customers])
    return result


def compare_offers(original: SimulationResult, revised: SimulationResult) -> OfferComparison | None:
    """Return vote differences between comparable reports, or None."""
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
