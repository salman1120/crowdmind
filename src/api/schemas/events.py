"""Stored progress and debate events used by run streams."""

import json
from dataclasses import dataclass
from typing import Literal

EventKind = Literal["progress", "reaction", "debate_turn"]


@dataclass(frozen=True)
class EventDraft:
    """Journal entry before storage assigns its sequence number."""
    key: str
    kind: EventKind
    payload: dict[str, int | str]


@dataclass(frozen=True)
class RunEvent:
    """Stored event containing its sequence, kind, and safe payload."""
    seq: int
    kind: EventKind
    payload: dict[str, int | str]

    def frame(self) -> str:
        """Serialize this event as a Server-Sent Events frame."""
        return f"id: {self.seq}\nevent: {self.kind}\ndata: {json.dumps(self.payload, ensure_ascii=False)}\n\n"


@dataclass(frozen=True)
class EventBatch:
    """A page of stored events with run status and optional queue position."""
    status: str
    events: list[RunEvent]
    queue: dict[str, int] | None = None
