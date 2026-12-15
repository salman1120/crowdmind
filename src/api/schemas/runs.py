"""Owner-visible run metadata and submission responses."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from src.api.schemas.learner_models import LearnerResult
from src.api.schemas.offers import OfferComparison
from src.api.schemas.product import IdeaInput, SimulationResult
from src.api.schemas.provider_status import ProviderFailureCode
from src.api.schemas.usage import AIUsage


#: Fields returned for a saved run in History.
class RunSummary(BaseModel):
    id: UUID
    idea_name: str
    status: str
    created_at: datetime
    simulation_kind: Literal["product", "learners"] = "product"
    display_price: str | None = Field(default=None, exclude_if=lambda value: value is None)


#: Owner-visible run state, progress, diagnostics, and result.
class RunDetail(RunSummary):
    idea: IdeaInput | None = None
    result: SimulationResult | LearnerResult | None = None
    prompt_hashes: dict[str, str] | None = None
    ai_usage: AIUsage | None = None
    share_available: bool = False
    can_test_offer: bool = False
    rerun_of: UUID | None = None
    offer_comparison: OfferComparison | None = None
    current_step: str | None = None
    progress: int = 0
    failure_code: str | None = None
    failure_message: str | None = None
    provider_failure_code: ProviderFailureCode | None = None
    provider_capacity_code: ProviderFailureCode | None = None
    retry_after_seconds: int | None = None
    queue: dict[str, int] | None = None


#: New run identifier and optional cached report returned after submission.
class AcceptedRun(BaseModel):
    runId: UUID
    cachedRun: RunDetail | None = Field(default=None, exclude_if=lambda value: value is None)
