"""Input and recovery records for durable simulation runs."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from src.api.schemas.evidence import Comment
from src.api.schemas.learner_models import LearnerInput
from src.api.schemas.offers import OfferReplay


#: Stored simulation inputs used to resume an interrupted run.
class RunInputs(BaseModel):
    founder_rows: list[Comment] = Field(default_factory=list)
    offer_replay: OfferReplay | None = None
    learner: LearnerInput | None = None
    market: Literal["India", "United States"] = "India"
    price_usd: str | None = None


@dataclass(frozen=True)
class RecoveryCandidate:
    """Owner, mode, and inputs for a recoverable simulation."""
    run_id: UUID
    owner_id: UUID
    mode: Literal["mock", "live"]
    inputs: RunInputs
