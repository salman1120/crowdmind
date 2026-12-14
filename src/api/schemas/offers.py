"""Saved offer evidence and comparison contracts."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from src.api.schemas.evidence import Comment
from src.api.schemas.personas import PersonaProfile
from src.api.schemas.product import Decision, EvidenceSummary, VoteTally


#: Research excerpts and summary replayed for a revised-offer run.
class OfferEvidence(BaseModel):
    summary: EvidenceSummary
    evidence: list[Comment]
    pools: list[list[Comment]]
    citations: list[Comment]


#: Saved persona identity and demographic profile for offer replay.
class OfferPersona(BaseModel):
    name: str
    profile: PersonaProfile


#: Reusable original panel evidence and its capture time.
class SavedOfferEvidence(BaseModel):
    captured_at: datetime
    evidence: OfferEvidence


#: Saved evidence and source run ID for testing the revised offer.
class OfferReplay(SavedOfferEvidence):
    parent_id: UUID
    personas: list[OfferPersona]


#: A persona's original and revised vote and reasons.
class VoteChange(BaseModel):
    name: str
    original: Decision
    revised: Decision
    original_reason: str
    revised_reason: str


#: Original vote tallies and the changed votes after offer replay.
class OfferComparison(BaseModel):
    original_before: VoteTally
    original_after: VoteTally
    changes: list[VoteChange]
