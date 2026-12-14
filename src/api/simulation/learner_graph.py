"""Run document comprehension through the shared panel graph."""

import logging
import re
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from operator import add
from typing import Annotated, Literal, NotRequired, TypedDict

from groq import BadRequestError
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langgraph.graph import StateGraph
from langgraph.types import Send
from langsmith import tracing_context
from pydantic import BaseModel, ValidationError

from src.api.observability.langfuse_tracing import graph_trace
from src.api.observability.model_usage import RunModelUsage, current_usage
from src.api.observability.telemetry import event
from src.api.providers.model_providers import Messages
from src.api.research.evidence import clean_text
from src.api.schemas.events import EventDraft
from src.api.schemas.learner_models import (
    LearnerInput,
    LearnerOpinion,
    LearnerOutcome,
    LearnerPanel,
    LearnerResult,
    LearnerRewrite,
    LearnerRewriteDraft,
    LearnerRoundDraft,
    LearnerVote,
    Level,
    Understanding,
)
from src.api.simulation.panel_graph import wire_panel_graph
from src.api.simulation.persona_evidence import InvalidPanelOutput
from src.api.simulation.prompts import prompt_hashes, prompt_json, prompt_text
from src.api.storage.run_checkpoint import CheckpointSaver

LEARNERS: tuple[tuple[str, Level], ...] = (
    ("Mira", "beginner"), ("Kabir", "beginner"), ("Isha", "intermediate"),
    ("Neel", "intermediate"), ("Tara", "advanced"),
)


class ArticleInput(TypedDict):
    """Initial state containing the lesson passed to the learner graph."""
    lesson: LearnerInput


class LearnerReaction(TypedDict):
    """State update containing the learner response assembled by a graph node."""
    opinion: LearnerVote


class LearnerState(ArticleInput):
    """Evidence, opinions, and report accumulated by learner graph nodes."""
    sentences: NotRequired[list[str]]
    panel: NotRequired[LearnerPanel]
    reactions: Annotated[list[LearnerVote], add]
    ordered: NotRequired[list[LearnerVote]]
    rounds: NotRequired[list[LearnerRoundDraft]]
    durable_events: Annotated[list[EventDraft], add]
    result: NotRequired[LearnerResult]


def article_sentences(article: str) -> list[str]:
    # Keep the original punctuation and spelling so report excerpts are exact substrings.
    """Extract source sentences for exact learner citation matching."""
    return [part.strip() for part in re.split(r'(?:(?<=[.!?।])|(?<=[.!?।]["”’]))\s+|\n[ \t]*\n+', article)
            if part.strip()]


def mock_panel(sentences: list[str], level: Level, *, round_number: int = 0) -> LearnerPanel:
    """Generate the deterministic fixture panel for the requested input."""
    level_weight = {"beginner": 0, "intermediate": 1, "advanced": 2}[level]
    difficult = max(range(len(sentences)), key=lambda i: len(sentences[i].split()))
    complexity = min(3, len(sentences[difficult].split()) // 12) + level_weight
    votes = []
    for i, _ in enumerate(LEARNERS, 1):
        gap = complexity - i + 1 - int(round_number > 0)
        verdict: Understanding = "LOST" if gap >= 2 else ("PARTIAL" if gap >= 0 else "UNDERSTOOD")
        reason = {"UNDERSTOOD": "I can follow the steps in this explanation.",
                  "PARTIAL": "I follow the main idea, but this sentence needs a simpler example.",
                  "LOST": "This sentence assumes knowledge I do not have."}[verdict]
        votes.append(LearnerVote(persona_id=i, decision=verdict, sentence_id=None if verdict == "UNDERSTOOD"
                                 else difficult + 1, reason=reason))
    return LearnerPanel(votes=votes)


def mock_rewrite(sentences: list[str], votes: list[LearnerVote]) -> LearnerRewriteDraft:
    """Return a deterministic rewrite for the selected article sentence."""
    target = next((vote.sentence_id for vote in votes if vote.sentence_id is not None), 1)
    sentence = sentences[target - 1]
    clauses = re.split(r"[,;:]\s+", sentence.rstrip(".!?।"), maxsplit=1)
    replacement = ". ".join(part.strip().capitalize() for part in clauses) + "." if len(clauses) > 1 else (
        f"Here is the main point: {sentence}"
    )
    return LearnerRewriteDraft(sentence_id=target, replacement=replacement[:340],
                               rationale="Introduce one idea at a time before giving the supporting detail.")


def run_learner_simulation(
    lesson: LearnerInput,
    on_node: Callable[[str, int], None],
    *,
    panel_chat: Runnable[Messages, LearnerPanel] | None = None,
    debate_chat: Runnable[Messages, LearnerRoundDraft] | None = None,
    step_scope: Callable[[str], AbstractContextManager[None]] | None = None,
    used_prompt_hashes: dict[str, str],
    run_usage: RunModelUsage,
    publish_events: Callable[[list[EventDraft]], None],
    checkpointer: CheckpointSaver | None = None,
    checkpoint_thread: str = "",
) -> LearnerResult:
    """Run the learner graph and return its validated report."""
    hashes = prompt_hashes()

    def frame(events: list[EventDraft]) -> list[EventDraft]:
        if checkpointer is None:
            publish_events(events)
        return events

    def validate_draft(draft: LearnerPanel, sentences: list[str]) -> None:
        if any(vote.sentence_id is not None and not 1 <= vote.sentence_id <= len(sentences) for vote in draft.votes):
            raise InvalidPanelOutput()
        if isinstance(draft, LearnerRoundDraft):
            rewrite = draft.rewrite
            if not 1 <= rewrite.sentence_id <= len(sentences) or (
                clean_text(rewrite.replacement).casefold() == clean_text(sentences[rewrite.sentence_id - 1]).casefold()
            ):
                raise InvalidPanelOutput()

    def invoke(
        step: str, prompt: str, model: Runnable[Messages, BaseModel], schema: type[LearnerPanel],
        payload: object, sentences: list[str],
    ) -> LearnerPanel:
        messages: Messages = [SystemMessage(content=prompt_text(prompt)), HumanMessage(content=prompt_json(payload))]
        with step_scope(step) if step_scope is not None else nullcontext():
            used_prompt_hashes[prompt] = hashes[prompt]
            for attempt in range(2):
                token = current_usage.set(run_usage)
                try:
                    run_usage.model_attempts += 1
                    draft = schema.model_validate(model.invoke(messages, config={"callbacks": [run_usage]}))
                    validate_draft(draft, sentences)
                    return draft
                except (InvalidPanelOutput, OutputParserException, ValidationError) as exc:
                    validation_error: Exception = exc
                    reason = type(exc).__name__
                except BadRequestError as exc:
                    body = exc.body
                    error = body.get("error", body) if isinstance(body, dict) else None
                    code = error.get("code") if isinstance(error, dict) else None
                    if not isinstance(code, str) or code not in {"tool_use_failed", "json_validate_failed"}:
                        raise
                    validation_error = exc
                    reason = code
                finally:
                    current_usage.reset(token)
                if attempt == 0:
                    event(logging.WARNING, step, "model_output_retry", code="INVALID_MODEL_OUTPUT",
                          reason=reason, error=validation_error)
                    run_usage.validation_retry()
                    used_prompt_hashes["LEARNER_RETRY_V1"] = hashes["LEARNER_RETRY_V1"]
                    messages.append(HumanMessage(content=prompt_text("LEARNER_RETRY_V1")))
                else:
                    event(logging.WARNING, step, "model_output_failed", code="INVALID_MODEL_OUTPUT",
                          reason=reason, error=validation_error)
        raise InvalidPanelOutput()

    def read_article(state: LearnerState) -> dict[str, object]:
        on_node("research", 0)
        return {"sentences": article_sentences(state["lesson"].article)}

    def article_payload(state: LearnerState) -> dict[str, object]:
        return {"target_level": lesson.level, "learners": LEARNERS,
                "sentences": [clean_text(sentence) for sentence in state["sentences"]], "sentence_ids_start_at": 1}

    def assess(state: LearnerState) -> dict[str, LearnerPanel]:
        on_node("personas", 33)
        sentences = state["sentences"]
        panel = (mock_panel(sentences, lesson.level) if panel_chat is None else
                 invoke("learner_personas", "LEARNER_PANEL_V1", panel_chat, LearnerPanel, article_payload(state), sentences))
        return {"panel": panel}

    def prepare_reactions(state: LearnerState) -> dict[str, object]:
        on_node("initial_votes", 66)
        return {"panel": state["panel"]}

    def fan_out(state: LearnerState) -> list[Send]:
        return [Send("react_persona", {"opinion": vote}) for vote in state["panel"].votes]

    def react(state: LearnerReaction) -> dict[str, object]:
        vote = state["opinion"]
        return {"reactions": [vote], "durable_events": frame([EventDraft(f"reaction:{vote.persona_id}", "reaction", {
            "persona_id": vote.persona_id, "name": LEARNERS[vote.persona_id - 1][0],
            "decision": vote.decision, "text": vote.reason,
        })])}

    def collect(state: LearnerState) -> dict[str, object]:
        return {"ordered": sorted(state["reactions"], key=lambda vote: vote.persona_id)}

    def debate(state: LearnerState) -> dict[str, object]:
        rounds = state.get("rounds", [])
        number = len(rounds) + 1
        on_node("debate", 78 + 5 * (number - 1))
        sentences = state["sentences"]
        if debate_chat is None:
            votes = mock_panel(sentences, lesson.level, round_number=number).votes
            draft = LearnerRoundDraft(votes=votes, rewrite=mock_rewrite(sentences, votes))
        else:
            last = rounds[-1].votes if rounds else state["ordered"]
            context = {**article_payload(state), "round": number,
                       "previous": [[v.persona_id, v.decision, v.sentence_id, v.reason] for v in last]}
            output = invoke(f"learner_debate_{number}", "LEARNER_DEBATE_V1", debate_chat,
                            LearnerRoundDraft, context, sentences)
            assert isinstance(output, LearnerRoundDraft)
            draft = output
        events = frame([EventDraft(f"debate:{number}:{vote.persona_id}", "debate_turn", {
            "round": number, "persona_id": vote.persona_id, "name": LEARNERS[vote.persona_id - 1][0],
            "decision": vote.decision, "text": vote.reason,
        }) for vote in draft.votes])
        return {"rounds": [*rounds, draft], "durable_events": events}

    def after_debate(state: LearnerState) -> Literal["debate", "report"]:
        return "report" if len(state["rounds"]) == 2 else "debate"

    def report(state: LearnerState) -> dict[str, LearnerResult]:
        on_node("report", 95)
        sentences = state["sentences"]
        final = state["rounds"][-1]
        rewrite = final.rewrite

        def opinion(vote: LearnerVote) -> LearnerOpinion:
            return LearnerOpinion(decision=vote.decision, reason=vote.reason,
                                  confused_sentence=sentences[vote.sentence_id - 1] if vote.sentence_id is not None else None)

        return {"result": LearnerResult(
            level=lesson.level,
            learners=[LearnerOutcome(name=name, level=level, before=opinion(before), after=opinion(after))
                      for (name, level), before, after in zip(LEARNERS, state["ordered"], final.votes, strict=True)],
            debate=[[opinion(vote) for vote in round_.votes] for round_ in state["rounds"]],
            rewrite=LearnerRewrite(original=sentences[rewrite.sentence_id - 1], replacement=rewrite.replacement,
                                   rationale=rewrite.rationale),
        )}

    trace = graph_trace("learner_panel")
    graph = StateGraph(LearnerState, input_schema=ArticleInput)
    graph.add_node("research", trace.node("research", read_article))
    graph.add_node("personas", trace.node("personas", assess))
    graph.add_node("prepare_reactions", trace.node("prepare_reactions", prepare_reactions))
    graph.add_node("react_persona", trace.node("react_persona", react), input_schema=LearnerReaction)
    graph.add_node("collect_reactions", trace.node("collect_reactions", collect))
    graph.add_node("debate", trace.node("debate", debate))
    graph.add_node("report", trace.node("report", report))
    wire_panel_graph(graph, fan_out, after_debate)
    runner = graph.compile(checkpointer=checkpointer)
    config: RunnableConfig = {"max_concurrency": 5}
    initial: ArticleInput | None = {"lesson": lesson}
    if checkpointer is not None:
        config["configurable"] = {"thread_id": checkpoint_thread}
        if runner.get_state(config).values:
            initial = None
    succeeded = False
    try:
        with tracing_context(enabled=False):
            output = runner.invoke(initial, config=config, durability="sync" if checkpointer is not None else None)
        result = LearnerResult.model_validate(output["result"])
        succeeded = True
        return result
    finally:
        trace.finish(succeeded)
