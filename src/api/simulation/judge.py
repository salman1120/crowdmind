"""Prepare scrubbed quality-judge inputs and produce deterministic mock scores."""

import re

from src.api.research.evidence import clean_text
from src.api.schemas.product import (
    Customer,
    IdeaInput,
    DebateRound,
    PanelReport,
    QualityCheck,
    QualityScore,
)
from src.api.simulation.prompts import prompt_json


def quality_payload(
    customers: list[Customer], rounds: list[DebateRound], panel: PanelReport, idea: IdeaInput,
) -> str:
    """Serialize redacted report evidence and arguments for the quality judge."""
    return prompt_json({
        "original_offer": {"currency": idea.currency, "price": idea.price},
        "panel": [
            [i, clean_text(customer.reason)[:150], clean_text(customer.citation.quote or "") if customer.citation else ""]
            for i, customer in enumerate(customers, 1)
        ],
        "debate": [
            [[turn.persona_id, clean_text(turn.objection or ""), clean_text(turn.text)[:72]]
             for turn in round_.turns] for round_ in rounds
        ],
        "objections": [[clean_text(item.label), item.persona_ids] for item in panel.objections],
        "better_offer": [panel.better_offer.kind, clean_text(panel.better_offer.summary), panel.better_offer.price],
    })


def mock_quality_check(customers: list[Customer]) -> QualityCheck:
    """Score reason support using shared words in customer citations."""
    unsupported = [
        i for i, customer in enumerate(customers, 1)
        if not (customer.citation and set(re.findall(r"\w{4,}", customer.reason.casefold()))
                & set(re.findall(r"\w{4,}", (customer.citation.quote or "").casefold())))
    ]
    return QualityCheck(
        reason_support=QualityScore(score=max(1, 5 - len(unsupported)), note="Mock check uses shared words."),
        objection_alignment=QualityScore(score=5, note="Mock objections come from the debate turns."),
        offer_fit=QualityScore(score=3, note="Mock offer tests an introductory discount."),
        unsupported_persona_ids=unsupported,
    )
