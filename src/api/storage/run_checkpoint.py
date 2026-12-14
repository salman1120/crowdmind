"""Persist LangGraph's synchronous checkpoints and pending writes in Postgres."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from threading import Lock
from typing import Any, Literal
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import ChannelVersions, Checkpoint, CheckpointMetadata
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pydantic import BaseModel, Field

from src.api.schemas.learner_models import LearnerInput
from src.api.observability.model_usage import AIUsage
from src.api.simulation.offer_replay import OfferReplay
from src.api.research.evidence import Comment
from src.api.storage.run_events import EventDraft


class RunLeaseBusy(Exception):
    pass


class RunInputs(BaseModel):
    founder_rows: list[Comment] = Field(default_factory=list)
    offer_replay: OfferReplay | None = None
    learner: LearnerInput | None = None


@dataclass(frozen=True)
class RecoveryCandidate:
    run_id: UUID
    owner_id: UUID
    mode: Literal["mock", "live"]
    inputs: RunInputs


class CheckpointSaver(InMemorySaver):
    """Journal the saver operations and replay them before continuing a graph."""

    def __init__(
        self, rows: list[tuple[str, bytes]],
        persist: Callable[[str, bytes, list[EventDraft]], None],
        metadata: Callable[[], tuple[dict[str, str], AIUsage]],
    ) -> None:
        super().__init__(serde=JsonPlusSerializer(pickle_fallback=False, allowed_msgpack_modules=[
            ("src.api.simulation", name) for name in (
                "IdeaInput", "SimulationResult", "PersonaPanel", "CustomerDraft", "Customer",
                "EvidenceSummary", "DebateRound", "DebateTurn", "BetterOffer", "PanelReport",
            )
        ] + [
            ("src.api.schemas.product", name) for name in (
                "IdeaInput", "SimulationResult", "PersonaPanel", "CustomerDraft", "Customer",
                "EvidenceSummary", "DebateRound", "DebateTurn", "BetterOffer", "PanelReport",
            )
        ] + [
            ("src.api.research", "Comment"), ("src.api.research.evidence", "Comment"), ("src.api.run_events", "EventDraft"), ("src.api.storage.run_events", "EventDraft"),
            ("src.api.offer_replay", "OfferEvidence"), ("src.api.simulation.offer_replay", "OfferEvidence"), ("langgraph.types", "Send"),
        ] + [
            ("src.api.learner_models", name) for name in (
                "LearnerInput", "LearnerPanel", "LearnerVote", "LearnerRoundDraft", "LearnerResult",
            )
        ] + [
            ("src.api.schemas.learner_models", name) for name in (
                "LearnerInput", "LearnerPanel", "LearnerVote", "LearnerRoundDraft", "LearnerResult",
            )
        ]))
        self.persist = persist
        self.metadata = metadata
        self.lock = Lock()
        self.previous_hashes: dict[str, str] = {}
        self.previous_usage: AIUsage | None = None
        for codec, data in rows:
            operation, args, hashes, usage = self.serde.loads_typed((codec, data))
            if operation == "put":
                super().put(*args)
            elif operation == "writes":
                super().put_writes(*args)
            else:
                raise ValueError("Invalid checkpoint operation")
            self.previous_hashes = hashes
            self.previous_usage = AIUsage.model_validate(usage)

    @staticmethod
    def _config(config: RunnableConfig) -> RunnableConfig:
        source = config.get("configurable") or {}
        return {"configurable": {key: source[key] for key in ("thread_id", "checkpoint_ns", "checkpoint_id")
                                 if key in source}}

    def _save(self, operation: str, args: tuple[object, ...], events: list[EventDraft]) -> None:
        hashes, usage = self.metadata()
        codec, data = self.serde.dumps_typed((operation, args, hashes, usage.model_dump()))
        self.persist(codec, data, events)

    def put(
        self, config: RunnableConfig, checkpoint: Checkpoint, metadata: CheckpointMetadata, new_versions: ChannelVersions,
    ) -> RunnableConfig:
        with self.lock:
            config = self._config(config)
            self._save("put", (config, checkpoint, metadata, new_versions), [])
            return super().put(config, checkpoint, metadata, new_versions)

    def put_writes(
        self, config: RunnableConfig, writes: Sequence[tuple[str, Any]], task_id: str, task_path: str = "",
    ) -> None:
        with self.lock:
            config = self._config(config)
            # A failed in-flight node can be retried after a crash. Never persist an exception body.
            completed = [(channel, value) for channel, value in writes if channel != "__error__"]
            if completed:
                events = [event for channel, values in completed if channel == "durable_events"
                          for event in values if isinstance(event, EventDraft)]
                self._save("writes", (config, completed, task_id, task_path), events)
            super().put_writes(config, writes, task_id, task_path)
