"""Fingerprint the admitted product inputs, including redacted founder evidence."""

import hashlib
import json
from decimal import Decimal

from src.api.schemas.evidence import Comment
from src.api.schemas.product import IdeaInput


def response_key(idea: IdeaInput, live: bool, founder_rows: list[Comment] | None) -> str:
    """Hash owner-run request inputs used for exact report-cache matching."""
    payload = [
        "product-v1", live, idea.name, idea.description, idea.target_customer,
        f"{Decimal(idea.price_inr):.2f}", idea.category or "",
        [(row.ref, row.text, row.date) for row in founder_rows or ()],
    ]
    if live or idea.market != "India":
        payload.extend(("launch-outlook-v1", idea.market, idea.price_usd))
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
