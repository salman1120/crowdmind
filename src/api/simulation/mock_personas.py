"""Deterministic mock panel profiles and initial votes."""

from decimal import Decimal

from src.api.schemas.personas import PersonaProfile
from src.api.schemas.product import Currency, CustomerDraft, PersonaPanel


def mock_panel(
    price: Decimal, profiles: list[PersonaProfile] | None = None, *, currency: Currency = "INR",
) -> PersonaPanel:
    """Generate the deterministic fixture panel for the requested input."""
    budgets: tuple[tuple[str, int, str], ...] = (
        ("Anika", 500, "price"),
        ("Dev", 1000, "convenience"),
        ("Leena", 1800, "quality"),
        ("Ravi", 2000, "flexibility"),
        ("Sara", 3000, "reliability"),
    )
    symbol = "$" if currency == "USD" else "₹"
    if currency == "USD":
        assert profiles is not None
        budgets = tuple(
            (name, profile.budget_usd or 0, priority)
            for (name, _, priority), profile in zip(budgets, profiles, strict=True)
        )
    elif profiles is not None:
        budgets = tuple(
            (name, profile.budget_inr if profile.budget_inr is not None else budget, priority)
            for (name, budget, priority), profile in zip(budgets, profiles, strict=True)
        )
    return PersonaPanel(customers=[
        CustomerDraft(
            name=name,
            decision="BUY" if price <= budget else "NO",
            reason=(
                f"The offer {'fits' if price <= budget else 'exceeds'} my {symbol}{budget} budget. "
                f"My main consideration is {priority}."
            ),
        )
        for name, budget, priority in budgets
    ])
