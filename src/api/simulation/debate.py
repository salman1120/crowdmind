"""Deterministic debate rounds for the keyless customer panel."""

from decimal import Decimal

from src.api.schemas.product import BetterOffer, Customer, DebateRound, IdeaInput


def mock_debate_round(idea: IdeaInput, customers: list[Customer], round_number: int) -> DebateRound:
    """Create a deterministic debate round and revised offer for the mock panel."""
    price = Decimal(idea.price)
    reduced_price = max(Decimal("0.01"), (price * Decimal("0.9")).quantize(Decimal("0.01")))
    discounted = reduced_price < price
    amount = f"{reduced_price:.2f}" if discounted else idea.price
    offer = BetterOffer(
        kind="price" if discounted else "plan",
        summary=("Keep the original terms and offer a lower introductory price." if discounted else
                 "Offer a one-time purchase with no minimum order or recurring commitment."),
        price_usd=amount if idea.currency == "USD" else None,
        price_inr=amount if idea.currency == "INR" else None,
    )
    return DebateRound.model_validate({
        "turns": [
            {
                "persona_id": persona_id,
                "text": customer.reason[:220] if round_number == 1 else (
                    "My vote stays the same after hearing the panel. " + customer.reason[:170]
                ),
                "decision": customer.decision,
                "objection": "Price" if customer.decision == "NO" else None,
            }
            for persona_id, customer in enumerate(customers, start=1)
        ],
        "better_offer": offer,
    })
