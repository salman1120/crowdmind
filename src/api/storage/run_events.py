"""Owner-scoped event journal and Server-Sent Events frames."""

import json
from dataclasses import dataclass
from typing import Literal

EventKind = Literal["progress", "reaction", "debate_turn"]


@dataclass(frozen=True)
class EventDraft:
    key: str
    kind: EventKind
    payload: dict[str, int | str]


@dataclass(frozen=True)
class RunEvent:
    seq: int
    kind: EventKind
    payload: dict[str, int | str]

    def frame(self) -> str:
        return f"id: {self.seq}\nevent: {self.kind}\ndata: {json.dumps(self.payload, ensure_ascii=False)}\n\n"


@dataclass(frozen=True)
class EventBatch:
    status: str
    events: list[RunEvent]
    queue: dict[str, int] | None = None
