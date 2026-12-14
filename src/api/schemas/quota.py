"""Run allowance returned to signed-in clients."""

from pydantic import BaseModel


#: Rolling allowance, remaining slots, and time until the next slot.
class RunQuota(BaseModel):
    limit: int
    remaining: int
    next_slot_in_seconds: int | None
