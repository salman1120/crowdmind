"""Signed report links and the public report projection."""

import hashlib
import hmac
import os
from time import time
from uuid import UUID

from src.api.research.evidence import clean_text
from src.api.schemas.product import BetterOffer, SimulationResult
from src.api.schemas.shares import SharedCustomer, SharedReport, ShareKey

SHARE_LIFETIME_SECONDS = 7 * 24 * 3600


class ShareUnavailable(Exception):
    """Raised when a signed report cannot be retrieved from storage."""
    pass








def share_secret() -> bytes | None:
    """Return the sufficiently long configured signing secret, or None."""
    secret = os.getenv("REPORT_SHARE_SECRET", "").encode()
    return secret if len(secret) >= 32 else None


def sign_share(key: ShareKey, secret: bytes) -> str:
    """Return a signed public link token for the supplied share key."""
    body = f"v1.{key.run_id.hex}.{key.nonce.hex}.{key.expires_at}"
    signature = hmac.new(secret, body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def verify_share(token: str, secret: bytes) -> ShareKey | None:
    """Return a verified, unexpired share key or None for an invalid token."""
    body, _, signature = token.rpartition(".")
    expected = hmac.new(secret, body.encode(), hashlib.sha256).hexdigest()
    if len(signature) != 64 or not signature.isascii() or not hmac.compare_digest(expected, signature):
        return None
    try:
        version, run_id, nonce, expires = body.split(".")
        expiry = int(expires)
        if version != "v1" or expiry <= time() or expiry > time() + SHARE_LIFETIME_SECONDS:
            return None
        return ShareKey(UUID(run_id), UUID(nonce), expiry)
    except ValueError:
        return None






def public_report(result: SimulationResult, *, founder_run: bool) -> SharedReport:
    """Return the public projection with founder evidence removed."""
    private_evidence = founder_run or bool(result.evidence and result.evidence.has_founder_evidence) or any(
        customer.citation and customer.citation.source == "founder" for customer in result.customers
    )

    def redact(value: str, placeholder: str) -> str:
        return placeholder if private_evidence else clean_text(value) or placeholder

    customers = []
    for i, customer in enumerate(result.customers, 1):
        citation = customer.citation
        if citation is not None:
            citation = None if citation.source == "founder" else citation.model_copy(update={
                "quote": clean_text(citation.quote) if citation.quote is not None else None,
                "author": clean_text(citation.author) if citation.author is not None else None,
            })
        customers.append(SharedCustomer(
            name=redact(customer.name, f"Persona {i}"), decision=customer.decision,
            reason=redact(customer.reason, "This reason is private."), citation=citation,
        ))

    report = result.report.model_copy(deep=True) if result.report is not None else None
    if report is not None:
        for i, objection in enumerate(report.objections, 1):
            objection.label = redact(objection.label, f"Private objection {i}")
        report.better_offer.summary = redact(report.better_offer.summary, "The offer details are private.")
        for round_ in report.debate:
            round_.better_offer.summary = redact(round_.better_offer.summary, "The offer details are private.")
            for turn in round_.turns:
                turn.text = redact(turn.text, "This debate turn is private.")
                if turn.objection:
                    turn.objection = redact(turn.objection, "Private objection")
        if private_evidence:
            private_offer = BetterOffer(kind="plan", summary="The offer details are private.", price_inr=None)
            report.better_offer = private_offer
            for round_ in report.debate:
                round_.better_offer = private_offer
            report.bias_flags = None
            report.quality_check = None
        else:
            for flag in report.bias_flags or []:
                flag.blocker = clean_text(flag.blocker) or "A blocker was identified."
            if report.quality_check is not None:
                for score in (report.quality_check.reason_support, report.quality_check.objection_alignment,
                              report.quality_check.offer_fit):
                    score.note = clean_text(score.note) or "The judge recorded this score."
    outlook = result.launch_outlook
    if outlook is not None and not private_evidence:
        outlook = outlook.model_copy(update={"reason": redact(outlook.reason, "The reasoning is unavailable.")})
    return SharedReport(
        launch_outlook=outlook if not private_evidence else None,
        buyPercent=result.buyPercent, confidence_range=result.confidence_range, customers=customers, report=report,
    )
