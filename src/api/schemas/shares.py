"""Signed share and public report contracts."""

from dataclasses import dataclass
from uuid import UUID

from pydantic import BaseModel, Field

from src.api.schemas.product import Citation, ConfidenceRange, Decision, LaunchOutlook, PanelReport


#: Signed share token supplied for a public report lookup.
class ShareInput(BaseModel):
    token: str = Field(min_length=1, max_length=180, repr=False)


#: Signed report token and its Unix expiration time.
class ShareLink(BaseModel):
    token: str
    expires_at: int


@dataclass(frozen=True)
class ShareKey:
    """Run ID, nonce, and expiry covered by a share signature."""
    run_id: UUID
    nonce: UUID
    expires_at: int


#: Public customer summary with a filtered citation.
class SharedCustomer(BaseModel):
    name: str
    decision: Decision
    reason: str
    citation: Citation | None


#: Read-only report projection scoped for anonymous display.
class SharedReport(BaseModel):
    buyPercent: int
    launch_outlook: LaunchOutlook | None = Field(default=None, exclude_if=lambda outlook: outlook is None)
    confidence_range: ConfidenceRange
    customers: list[SharedCustomer]
    report: PanelReport | None
