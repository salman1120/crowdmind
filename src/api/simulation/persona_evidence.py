"""Attach citations and enforce evidence assignments for customer personas."""

from decimal import Decimal
from itertools import product
from typing import Literal

from src.api.research.evidence import InsufficientEvidence
from src.api.research.hybrid_search import MIN_RELEVANT_SOURCES, source_ref
from src.api.schemas.evidence import Comment
from src.api.schemas.personas import PersonaProfile
from src.api.schemas.product import Citation, Customer, CustomerDraft, PersonaPanel


class InvalidPanelOutput(Exception):
    """The model did not produce a valid panel after retrying."""


class PersonaEvidenceViolation(InvalidPanelOutput):
    """Raised with the specific evidence rule that a generated persona failed."""
    def __init__(self, rule: Literal[
        "EVIDENCE_REF_OUTSIDE_LENS", "EVIDENCE_PARENT_DIVERSITY", "EVIDENCE_REF_NOT_ASSIGNED",
        "EVIDENCE_REF_NOT_DISTINCT", "EVIDENCE_REF_UNKNOWN",
    ]) -> None:
        super().__init__(rule)
        self.rule = rule


class InvalidCitationOutput(InvalidPanelOutput):
    """A customer could not be bound to the evidence comment behind its reason."""


def bind_citation(customer: CustomerDraft, source: Comment) -> Customer:
    """Attach source metadata and an exact excerpt to a validated customer draft."""
    return Customer(**customer.model_dump(), citation=Citation(
        quote=source.text, video_url=source.video_url, is_fixture=source.is_fixture, source=source.source,
        rating=source.rating, author=source.author, license_name=source.license_name, date=source.date if source.source in {"app_store", "founder"} else None,
    ))


def validate_reason_evidence(panel: PersonaPanel, evidence: list[Comment]) -> PersonaPanel:
    """Return the panel or raise when references are missing or repeated."""
    available = {comment.ref for comment in evidence}
    refs = {customer.evidence_ref for customer in panel.customers}
    if not refs.issubset(available):
        raise PersonaEvidenceViolation("EVIDENCE_REF_UNKNOWN")
    if len(refs) != len(panel.customers):
        raise PersonaEvidenceViolation("EVIDENCE_REF_NOT_DISTINCT")
    return panel


PERSONA_LENSES = (
    "price and affordability", "reliability and convenience", "quality and experience",
    "flexibility and fit", "trust and support",
)


def assign_persona_evidence(pools: list[list[Comment]]) -> tuple[Comment, ...]:
    # Each lens has at most five ranked excerpts. Favor distinct parent reviews,
    # then keep as much of the retrieval ranking as possible.
    """Select ranked excerpts for each persona or raise for insufficient source diversity."""
    choices = (tuple(enumerate(pool)) for pool in pools)

    def priority(assignment: tuple[tuple[int, Comment], ...]) -> tuple[int, int]:
        return -len({source_ref(comment) for _, comment in assignment}), sum(rank for rank, _ in assignment)

    best = min(product(*choices), key=priority, default=())
    if len({source_ref(comment) for _, comment in best}) < MIN_RELEVANT_SOURCES:
        raise InsufficientEvidence()
    return tuple(comment for _, comment in best)


def validate_persona_evidence(panel: PersonaPanel, pools: list[list[Comment]]) -> PersonaPanel:
    """Reject out-of-pool references or insufficient parent source diversity."""
    parents = set()
    for customer, pool in zip(panel.customers, pools, strict=True):
        source = next((comment for comment in pool if comment.ref == customer.evidence_ref), None)
        if source is None:
            raise PersonaEvidenceViolation("EVIDENCE_REF_OUTSIDE_LENS")
        parents.add(source_ref(source))
    if len(parents) < MIN_RELEVANT_SOURCES:
        raise PersonaEvidenceViolation("EVIDENCE_PARENT_DIVERSITY")
    return panel


def over_budget_reason(price: Decimal, profile: PersonaProfile) -> str | None:
    """Return the persona's affordability objection if the offer exceeds budget."""
    if profile.budget_inr is None or price <= profile.budget_inr:
        return None
    return f"The original price is above my ₹{profile.budget_inr:,} budget."
