"""Aggregate panel votes and build a simulation report."""

from collections import defaultdict
from decimal import Decimal
from math import sqrt

from src.api.schemas.product import (
    BetterOffer,
    BiasFlag,
    ConfidenceRange,
    Customer,
    DebateRound,
    Decision,
    EvidenceSummary,
    Objection,
    PanelReport,
    Segmentation,
    SegmentTally,
    SimulationResult,
    VoteTally,
)


def summarize_price_offer(offer: BetterOffer, customers: list[Customer]) -> BetterOffer:
    """Describe a price-only recommendation using the panel's recorded budgets."""
    if offer.kind != "price" or offer.price is None:
        return offer

    budgets = [
        customer.profile.budget_usd if offer.price_usd is not None else customer.profile.budget_inr
        for customer in customers if customer.profile is not None
    ]
    known_budgets = [budget for budget in budgets if budget is not None]
    if not known_budgets:
        return offer.model_copy(update={"summary": "Test the revised price with customers"})

    amount = Decimal(offer.price)
    fits = sum(amount <= budget for budget in known_budgets)
    scope = "simulated budgets" if len(known_budgets) == len(customers) else "recorded simulated budgets"
    return offer.model_copy(update={"summary": f"The revised price fits {fits} of {len(known_budgets)} {scope}"})


def segment_votes(customers: list[Customer], final_votes: list[Decision]) -> Segmentation | None:
    """Return before and after tallies by demographic segment when available."""
    groups: dict[str, dict[str, list[tuple[Decision, Decision]]]] = {
        "city_tier": defaultdict(list), "income_band": defaultdict(list), "age_band": defaultdict(list),
    }
    for customer, final_vote in zip(customers, final_votes, strict=True):
        profile = customer.profile
        if profile is None:
            continue
        income = f"₹{profile.income_min_inr:,}–₹{profile.income_max_inr:,}/month"
        if profile.income_min_usd is not None and profile.income_max_usd is not None:
            income = f"${profile.income_min_usd:,}–${profile.income_max_usd:,}/month"
        labels = {
            "city_tier": profile.city_tier,
            "income_band": income,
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


def build_result(
    customers: list[Customer], rounds: list[DebateRound], evidence: EvidenceSummary | None,
    *, bias_flags: list[BiasFlag] | None = None,
) -> SimulationResult:
    """Aggregate the final rounds and bias flags into a purchase-intent report."""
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
