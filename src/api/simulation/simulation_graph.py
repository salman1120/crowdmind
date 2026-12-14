import json
import logging
import os
import re
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import product
from operator import add
from time import monotonic
from typing import Annotated, Literal, NotRequired, TypedDict

from groq import BadRequestError, GroqError
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_groq import ChatGroq
from langgraph.graph import StateGraph
from langgraph.types import Send
from langsmith import tracing_context
from pydantic import ValidationError

from src.api.simulation.demographics import PersonaProfile, sample_profiles
from src.api.providers.groq_budget import ModelCapacityError, ModelRequestTooLarge
from src.api.observability.langfuse_tracing import graph_trace
from src.api.providers.model_providers import (
    MODEL_TIMEOUT_SECONDS, FakeProvider, GeminiRequestError, Messages, Model, provider_failure_code,
)
from src.api.observability.model_usage import RunModelUsage, current_usage
from src.api.research.hybrid_search import EVIDENCE_LIMIT, MIN_RELEVANT_SOURCES, source_ref
from src.api.simulation.objections import group_objections, summarize_groups
from src.api.simulation.offer_replay import OfferEvidence, OfferReplay
from src.api.simulation.panel_graph import wire_panel_graph
from src.api.simulation.prompts import prompt_hashes, prompt_text
from src.api.core.rate_limit import RateLimitUnavailable
from src.api.research.evidence import (
    Comment,
    InsufficientEvidence,
    MockResearch,
    Research,
    ResearchUnavailable,
    fake_embedding,
    clean_text,
    persona_query,
    reason_query,
    resolve_category,
    sanitize_city,
    sanitize_search_phrase,
)
from src.api.storage.run_checkpoint import CheckpointSaver
from src.api.storage.run_events import EventDraft
from src.api.schemas.product import (
    BetterOffer,
    BiasFlag,
    BiasFlags,
    Citation,
    Customer,
    CustomerDraft,
    DebateRound,
    DebateTurn,
    EvidenceSummary,
    IdeaInput,
    ObjectionNames,
    QualityCheck,
    QualityScore,
    PersonaAnswer,
    PersonaAnswers,
    PersonaPanel,
    SearchPhrase,
    SimulationResult,
    build_result,
    mock_panel,
)
from src.api.observability.telemetry import event, timed_step

logger = logging.getLogger(__name__)


class InvalidPanelOutput(Exception):
    """The model did not produce a valid panel after retrying."""


class PersonaEvidenceViolation(InvalidPanelOutput):
    def __init__(self, rule: Literal[
        "EVIDENCE_REF_OUTSIDE_LENS", "EVIDENCE_PARENT_DIVERSITY", "EVIDENCE_REF_NOT_ASSIGNED",
        "EVIDENCE_REF_NOT_DISTINCT", "EVIDENCE_REF_UNKNOWN",
    ]) -> None:
        super().__init__(rule)
        self.rule = rule


class InvalidCitationOutput(InvalidPanelOutput):
    """A customer could not be bound to the evidence comment behind its reason."""


class ReactionInput(TypedDict):
    position: int
    customer: CustomerDraft
    source: Comment


class SimulationInput(TypedDict):
    idea: IdeaInput


class SimulationState(SimulationInput):
    category: NotRequired[str]
    evidence: NotRequired[list[Comment]]
    persona_evidence: NotRequired[list[list[Comment]]]
    summary: NotRequired[EvidenceSummary]
    panel: NotRequired[PersonaPanel]
    customers: NotRequired[list[Customer]]
    reaction_inputs: NotRequired[list[ReactionInput]]
    reaction_started: NotRequired[float]
    reactions_by_position: Annotated[list[tuple[int, Customer]], add]
    debate_rounds: NotRequired[list[DebateRound]]
    result: NotRequired[SimulationResult]
    durable_events: Annotated[list[EventDraft], add]
    mock_corpus: NotRequired[list[Comment]]
    evidence_captured_at: NotRequired[datetime]
    offer_snapshot: NotRequired[OfferEvidence]


def prompt_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def fake_chat(output: Model, schema: type[Model]) -> Runnable[Messages, Model]:
    return FakeProvider(output).structured(schema)


def mock_chat(
    idea: IdeaInput, *, use_budgets: bool = False, profiles: list[PersonaProfile] | None = None,
) -> Runnable[Messages, PersonaPanel]:
    if profiles is None and use_budgets:
        profiles = sample_profiles(idea.model_dump_json(), 5)
    return fake_chat(mock_panel(Decimal(idea.price_inr), profiles), PersonaPanel)


def mock_debate_round(idea: IdeaInput, customers: list[Customer], round_number: int) -> DebateRound:
    price = Decimal(idea.price_inr)
    reduced_price = max(Decimal("0.01"), (price * Decimal("0.9")).quantize(Decimal("0.01")))
    offer = BetterOffer(
        kind="price", summary="Keep the original terms and offer a lower introductory price.",
        price_inr=f"{reduced_price:.2f}",
    ) if reduced_price < price else BetterOffer(
        kind="plan", summary="Offer a one-time purchase with no minimum order or recurring commitment.",
        price_inr=idea.price_inr,
    )
    return DebateRound.model_validate({
        "turns": [
            {
                "persona_id": persona_id,
                "text": customer.reason[:220] if round_number == 1 else (
                    "My vote stays the same after hearing the panel. " + customer.reason[:170]
                ),
                "decision": customer.decision,
                "objection": "Price" if customer.decision == "NO" else None,
            }
            for persona_id, customer in enumerate(customers, start=1)
        ],
        "better_offer": offer,
    })


def live_model(model_name: str | None = None) -> ChatGroq:
    return ChatGroq(
        model=model_name or os.environ.get("GROQ_MODEL") or "openai/gpt-oss-20b",
        temperature=0,
        timeout=MODEL_TIMEOUT_SECONDS,
        max_retries=0,
        reasoning_effort="low",
    )


def bind_citation(customer: CustomerDraft, source: Comment) -> Customer:
    return Customer(**customer.model_dump(), citation=Citation(
        quote=source.text, video_url=source.video_url, is_fixture=source.is_fixture, source=source.source,
        rating=source.rating, author=source.author, license_name=source.license_name, date=source.date if source.source in {"app_store", "founder"} else None,
    ))


def validate_reason_evidence(panel: PersonaPanel, evidence: list[Comment]) -> PersonaPanel:
    available = {comment.ref for comment in evidence}
    refs = {customer.evidence_ref for customer in panel.customers}
    if not refs.issubset(available):
        raise PersonaEvidenceViolation("EVIDENCE_REF_UNKNOWN")
    if len(refs) != len(panel.customers):
        raise PersonaEvidenceViolation("EVIDENCE_REF_NOT_DISTINCT")
    return panel


PERSONA_LENSES = (
    "price and affordability", "reliability and convenience", "quality and experience",
    "flexibility and fit", "trust and support",
)


def assign_persona_evidence(pools: list[list[Comment]]) -> tuple[Comment, ...]:
    # Each lens has at most five ranked excerpts. Favor distinct parent reviews,
    # then keep as much of the retrieval ranking as possible.
    choices = (tuple(enumerate(pool)) for pool in pools)

    def priority(assignment: tuple[tuple[int, Comment], ...]) -> tuple[int, int]:
        return -len({source_ref(comment) for _, comment in assignment}), sum(rank for rank, _ in assignment)

    best = min(product(*choices), key=priority, default=())
    if len({source_ref(comment) for _, comment in best}) < MIN_RELEVANT_SOURCES:
        raise InsufficientEvidence()
    return tuple(comment for _, comment in best)


def validate_persona_evidence(panel: PersonaPanel, pools: list[list[Comment]]) -> PersonaPanel:
    parents = set()
    for customer, pool in zip(panel.customers, pools, strict=True):
        source = next((comment for comment in pool if comment.ref == customer.evidence_ref), None)
        if source is None:
            raise PersonaEvidenceViolation("EVIDENCE_REF_OUTSIDE_LENS")
        parents.add(source_ref(source))
    if len(parents) < MIN_RELEVANT_SOURCES:
        raise PersonaEvidenceViolation("EVIDENCE_PARENT_DIVERSITY")
    return panel


def over_budget_reason(price: Decimal, profile: PersonaProfile) -> str | None:
    if profile.budget_inr is None or price <= profile.budget_inr:
        return None
    return f"The original price is above my ₹{profile.budget_inr:,} budget."


def run_simulation(
    idea: IdeaInput,
    chat: Runnable[Messages, PersonaPanel],
    on_node: Callable[[str, int], None] | None = None,
    *,
    research: Research | None = None,
    grounded: bool = False,
    category_chat: Runnable[Messages, SearchPhrase] | None = None,
    debate_chat: Runnable[Messages, DebateRound] | None = None,
    step_scope: Callable[[str], AbstractContextManager[None]] | None = None,
    use_persona_pools: bool = False,
    profile_seed: str | None = None,
    calibrate: bool = False,
    answer_chat: Runnable[Messages, PersonaAnswers] | None = None,
    bias_chat: Runnable[Messages, BiasFlags] | None = None,
    used_prompt_hashes: dict[str, str] | None = None,
    run_usage: RunModelUsage | None = None,
    objection_embed: Callable[[list[str]], list[list[float]]] | None = None,
    objection_names: Runnable[Messages, ObjectionNames] | None = None,
    optional_deadline: float | None = None,
    quality_chat: Runnable[Messages, QualityCheck] | None = None,
    offer_replay: OfferReplay | None = None,
    save_offer_evidence: Callable[[OfferEvidence, datetime | None], None] | None = None,
    publish_events: Callable[[list[EventDraft]], None] | None = None,
    checkpointer: CheckpointSaver | None = None,
    checkpoint_thread: str = "",
) -> SimulationResult:
    index = research if research is not None else MockResearch()
    profiles = ([persona.profile for persona in offer_replay.personas] if offer_replay is not None
                else sample_profiles(profile_seed or idea.model_dump_json(), 5))
    price = Decimal(idea.price_inr)
    budget_reasons = [over_budget_reason(price, profile) for profile in profiles] if calibrate else [None] * 5
    retry_available = True
    usage = run_usage if run_usage is not None else RunModelUsage()
    available_hashes = prompt_hashes() if used_prompt_hashes is not None else {}

    def call_model(model: Runnable[Messages, Model], messages: Messages) -> Model:
        usage.model_attempts += 1
        token = current_usage.set(usage)
        try:
            return model.invoke(messages, config={"callbacks": [usage]})
        finally:
            current_usage.reset(token)

    @timed_step("model.structured_output")
    def invoke(
        step: str,
        operation: Callable[[Messages], Model],
        names: tuple[str, ...],
        payload: str,
        correction: str,
        error: type[InvalidPanelOutput],
    ) -> Model:
        nonlocal retry_available
        can_retry = retry_available if step_scope is None else True
        messages: Messages = [SystemMessage(content="".join(map(prompt_text, names))), HumanMessage(content=payload)]
        used_names = names
        with step_scope(step) if step_scope is not None else nullcontext():
            while True:
                if used_prompt_hashes is not None:
                    used_prompt_hashes.update({name: available_hashes[name] for name in used_names})
                try:
                    return operation(messages)
                except (OutputParserException, ValidationError, InvalidPanelOutput) as exc:
                    validation_error: Exception = exc
                    reason = exc.rule if isinstance(exc, PersonaEvidenceViolation) else type(exc).__name__
                except BadRequestError as exc:
                    body = exc.body
                    details = body.get("error", body) if isinstance(body, dict) else None
                    code = details.get("code") if isinstance(details, dict) else None
                    if not isinstance(code, str) or code not in ("tool_use_failed", "json_validate_failed"):
                        raise
                    validation_error = exc
                    reason = code
                if not can_retry:
                    event(logging.WARNING, step, "model_output_failed", code="INVALID_MODEL_OUTPUT",
                          reason=reason, error=validation_error)
                    raise error() from None
                usage.validation_retry()
                event(logging.WARNING, step, "model_output_retry", code="INVALID_MODEL_OUTPUT",
                          reason=reason, error=validation_error)
                if step_scope is None:
                    retry_available = False
                can_retry = False
                messages = [*messages, HumanMessage(content=prompt_text(correction))]
                used_names = (*names, correction)

    def time_for(seconds: float) -> bool:
        return optional_deadline is None or monotonic() + seconds < optional_deadline

    def invoke_optional(step: str, model: Runnable[Messages, Model], name: str, payload: str) -> Model | None:
        if not time_for(MODEL_TIMEOUT_SECONDS + 8):
            event(logging.INFO, step, "skipped", reason="INSUFFICIENT_TIME")
            return None
        try:
            with step_scope(step) if step_scope is not None else nullcontext():
                if used_prompt_hashes is not None:
                    used_prompt_hashes[name] = available_hashes[name]
                return call_model(model, [SystemMessage(content=prompt_text(name)), HumanMessage(content=payload)])
        except (GroqError, GeminiRequestError, ModelCapacityError, ModelRequestTooLarge, RateLimitUnavailable,
                TimeoutError, OutputParserException, ValidationError) as exc:
            code = ("INVALID_MODEL_OUTPUT" if isinstance(exc, (OutputParserException, ValidationError))
                    else provider_failure_code(exc))
            event(logging.WARNING, step, "skipped", code=code, reason=type(exc).__name__)
            return None

    def progress(step: str, value: int) -> None:
        if on_node is not None:
            on_node(step, value)

    def rank_evidence(
        category: str, description: str, corpus: list[Comment],
    ) -> tuple[list[Comment], list[Comment], list[list[Comment]]]:
        base = persona_query(category, description)
        if use_persona_pools:
            pools = index.retrieve([f"{base} {lens}" for lens in PERSONA_LENSES], limit=EVIDENCE_LIMIT)
            if len(pools) != len(PERSONA_LENSES) or any(
                len({source_ref(comment) for comment in group}) < MIN_RELEVANT_SOURCES for group in pools
            ):
                raise InsufficientEvidence()
            return corpus, list({comment.ref: comment for group in pools for comment in group}.values()), pools
        evidence_batches = index.retrieve([base], limit=12)
        if not corpus or len(evidence_batches) != 1 or not evidence_batches[0]:
            raise InsufficientEvidence()
        if grounded and len(evidence_batches[0]) < 5:
            event(logging.DEBUG, "personas.evidence", "failed", code="TOO_FEW_DISTINCT_MATCHES")
            raise InsufficientEvidence()
        return corpus, evidence_batches[0], []

    def search(
        category: str, description: str, *, local: bool = False,
    ) -> tuple[list[Comment], list[Comment], list[list[Comment]]]:
        index_category = getattr(index, "index_local", index.index) if local else index.index
        corpus = index_category(category)
        try:
            return rank_evidence(category, description, corpus)
        except InsufficientEvidence:
            if getattr(index, "evidence_cache", None) != "semantic":
                raise
            fresh = getattr(index, "index_without_semantic")(category)
            return rank_evidence(category, description, fresh)

    @timed_step("graph.research", level=logging.INFO)
    def find_evidence(state: SimulationState) -> dict[str, object]:
        progress("research", 0)
        if offer_replay is not None:
            snapshot = offer_replay.evidence
            return {"category": snapshot.summary.search_phrase, "evidence": snapshot.evidence,
                    "persona_evidence": snapshot.pools, "summary": snapshot.summary,
                    "evidence_captured_at": offer_replay.captured_at}
        input_idea = state["idea"]
        city = None
        if category_chat is None:
            category = resolve_category(input_idea)
        else:
            phrase = invoke(
                "category",
                lambda messages: SearchPhrase.model_validate(call_model(category_chat, messages)),
                ("CATEGORY_V1",), prompt_json({
                    "name": clean_text(input_idea.name), "description": clean_text(input_idea.description),
                    "target_customer": clean_text(input_idea.target_customer),
                }),
                "CATEGORY_RETRY_V1",
                InvalidPanelOutput,
            )
            category = resolve_category(input_idea) if input_idea.category else sanitize_search_phrase(phrase.phrase)
            city = sanitize_city(phrase.city)
        search_phrase, city_search_used = category, False
        found = None
        if city is not None:
            try:
                found = search(f"{category} {city}", input_idea.description, local=True)
                search_phrase, city_search_used = f"{category} {city}", True
            except InsufficientEvidence:
                event(logging.DEBUG, "research.city_search", "failed", code="CITY_EVIDENCE_TOO_THIN")
        corpus, evidence, pools = found if found is not None else search(category, input_idea.description)
        # Free-text comments often write the city in lowercase, so count whole-word mentions in any case.
        mention = re.compile(rf"\b{re.escape(city)}\b", re.IGNORECASE) if city else None
        city_mentions = len({source_ref(comment) for comment in evidence if mention and mention.search(comment.text)})
        logger.debug(
            "[CM] step=research.evidence_scope city_search_used=%s city_mentions=%d evidence_count=%d",
            city_search_used, city_mentions, len(evidence),
        )
        has_hacker_news = any(comment.source == "hacker_news" for comment in evidence)
        has_app_store = any(comment.source == "app_store" for comment in evidence)
        has_stack_exchange = any(comment.source == "stack_exchange" for comment in evidence)
        has_bluesky = any(comment.source == "bluesky" for comment in evidence)
        has_mastodon = any(comment.source == "mastodon" for comment in evidence)
        has_play_store = any(comment.source == "play_store" for comment in evidence)
        has_dataset = any(comment.source == "dataset" for comment in evidence)
        has_founder = any(comment.source == "founder" for comment in evidence)
        counted_sources = evidence if any((has_founder, has_hacker_news, has_app_store, has_stack_exchange,
                                           has_bluesky, has_mastodon, has_play_store, has_dataset)) else corpus
        return {"category": search_phrase, "evidence": evidence, "persona_evidence": pools,
                "evidence_captured_at": getattr(index, "evidence_created_at", None) or datetime.now(UTC),
                "mock_corpus": list(corpus) if isinstance(index, MockResearch) else [], "summary": EvidenceSummary(
            search_phrase=search_phrase, city=city, city_search_used=city_search_used,
                from_cache=getattr(index, "evidence_cache", None),
            video_count=len({comment.video_url for comment in counted_sources if comment.source in (None, "youtube")}),
            has_hacker_news=has_hacker_news, has_app_store=has_app_store, has_stack_exchange=has_stack_exchange,
            has_bluesky=has_bluesky, has_mastodon=has_mastodon, has_founder_evidence=has_founder,
            has_play_store=has_play_store, has_dataset=has_dataset,
            comment_count=len({source_ref(comment) for comment in evidence}), city_mentions=city_mentions,
        )}

    @timed_step("graph.personas", level=logging.INFO)
    def personas(state: SimulationState) -> dict[str, PersonaPanel]:
        progress("personas", 33)
        idea_data = state["idea"].model_dump(exclude={"category"})
        idea_data = {key: clean_text(value) if key != "price_inr" else value
                     for key, value in idea_data.items()}
        idea_data["category"] = state["category"]
        pools = state.get("persona_evidence", [])
        evidence = state["evidence"]
        payload: dict[str, object] = {"idea": idea_data}
        assigned = assign_persona_evidence(pools) if pools else ()
        if assigned:
            payload["lenses"] = [
                {"lens": lens, "evidence_ref": source.ref, "excerpt": source.text,
                 **({"stars": source.rating} if source.rating is not None else {})}
                for lens, source in zip(PERSONA_LENSES, assigned, strict=True)
            ]
        else:
            payload["evidence"] = [{"source_ref": source.ref, "text": source.text} for source in evidence]

        if grounded:
            payload["profiles"] = [
                [p.age, p.income_min_inr, p.income_max_inr, p.city_tier, p.work_status, p.occupation,
                 *([p.budget_inr] if calibrate else [])]
                for p in profiles
            ]

        if offer_replay is not None:
            payload["persona_names"] = [persona.name for persona in offer_replay.personas]

        def generate(messages: Messages) -> PersonaPanel:
            panel = PersonaPanel.model_validate(call_model(chat, messages))
            if offer_replay is not None:
                panel = PersonaPanel(customers=[
                    draft.model_copy(update={"name": persona.name})
                    for draft, persona in zip(panel.customers, offer_replay.personas, strict=True)
                ])
            if assigned:
                validate_persona_evidence(panel, pools)
                if any(customer.evidence_ref != source.ref
                       for customer, source in zip(panel.customers, assigned, strict=True)):
                    raise PersonaEvidenceViolation("EVIDENCE_REF_NOT_ASSIGNED")
                return panel
            return validate_reason_evidence(panel, evidence) if grounded else panel

        system: tuple[str, ...] = ("PERSONAS_BY_LENS_V2" if pools else "PERSONAS_V1",)
        if calibrate and grounded:
            system += ("AFFORDABILITY_V1",)
        if offer_replay is not None:
            system += ("OFFER_REPLAY_PERSONAS_V1",)
        panel = invoke(
            "personas_sample" if calibrate else "personas",
            generate,
            system, prompt_json(payload),
            "RETRY_BY_LENS_V2" if pools else "RETRY_V1",
            InvalidPanelOutput,
        )
        if not calibrate:
            return {"panel": panel}

        drafts = panel.customers
        cited = {comment.ref: comment.text for comment in evidence}
        vote_payload = prompt_json({
            "idea": [idea_data["name"], str(idea_data["description"])[:220], idea_data["price_inr"]],
            "personas": [
                [i, draft.name, profile.income_min_inr, profile.income_max_inr, profile.budget_inr,
                 profile.city_tier, profile.occupation, cited.get(draft.evidence_ref or "", "")]
                for i, (draft, profile) in enumerate(zip(drafts, profiles, strict=True), 1)
            ],
        })
        voter = answer_chat or fake_chat(PersonaAnswers(answers=[
            PersonaAnswer(persona_id=i, decision=draft.decision, reason=draft.reason[:120])
            for i, draft in enumerate(drafts, 1)
        ]), PersonaAnswers)

        def answer(messages: Messages) -> PersonaAnswers:
            return PersonaAnswers.model_validate(call_model(voter, messages))

        repeated = [
            invoke(f"persona_vote_{number}", answer, ("PERSONA_REANSWER_V1",), vote_payload, "PERSONA_REANSWER_RETRY_V1",
                   InvalidPanelOutput).answers
            for number in (2, 3)
        ]
        calibrated = []
        for i, (draft, repeated_a, repeated_b) in enumerate(zip(drafts, *repeated, strict=True)):
            choices = (draft, repeated_a, repeated_b)
            majority = "BUY" if sum(choice.decision == "BUY" for choice in choices) >= 2 else "NO"
            explanation = next(choice.reason for choice in choices if choice.decision == majority)
            cap_reason = budget_reasons[i]
            calibrated.append(draft.model_copy(update={
                "decision": "NO" if cap_reason else majority, "reason": cap_reason or explanation,
            }))
        return {"panel": PersonaPanel(customers=calibrated)}

    @timed_step("graph.reactions.prepare")
    def prepare_reactions(state: SimulationState) -> dict[str, object]:
        started = monotonic()
        progress("initial_votes", 66)
        panel = state["panel"]
        evidence = {comment.ref: comment for comment in state["evidence"]}
        unanchored = [customer for customer in panel.customers if customer.evidence_ref is None]
        if grounded and unanchored:
            raise InvalidCitationOutput()
        # Keep the mock fallback as one batched retrieval. Live reactions use the
        # already verified evidence, with no concurrent access to the research client.
        if unanchored and offer_replay is None and isinstance(index, MockResearch) and not index.comments:
            index.restore(state["category"], state.get("mock_corpus", []))
        fallback = iter(index.retrieve([
            reason_query(customer.reason) or state["category"] for customer in unanchored
        ]) if unanchored and offer_replay is None else [])
        inputs: list[ReactionInput] = []
        for position, customer in enumerate(panel.customers):
            if customer.evidence_ref is None:
                pool = [offer_replay.evidence.citations[position]] if offer_replay is not None else next(fallback, [])
                if not pool:
                    raise InsufficientEvidence()
                source = pool[0]
            else:
                matched_source = evidence.get(customer.evidence_ref)
                if matched_source is None:
                    event(logging.DEBUG, "reactions.citation", "failed", code="UNKNOWN_EVIDENCE_REF")
                    raise InvalidCitationOutput()
                source = matched_source
            inputs.append({"position": position, "customer": customer, "source": source})
        return {"reaction_inputs": inputs, "reaction_started": started, "offer_snapshot": OfferEvidence(
            summary=state["summary"], evidence=state["evidence"], pools=state.get("persona_evidence", []),
            citations=[item["source"] for item in inputs],
        )}


    def fan_out(state: SimulationState) -> list[Send]:
        return [Send("react_persona", reaction) for reaction in state["reaction_inputs"]]

    @timed_step("graph.reactions.persona")
    def react_persona(state: ReactionInput) -> dict[str, object]:
        source = state["source"]
        event(logging.DEBUG, "reactions.citation", "bound")
        customer = bind_citation(state["customer"], source)
        position = state["position"]
        events = [EventDraft(f"reaction:{position}", "reaction", {
            "persona_id": position + 1, "name": customer.name, "decision": customer.decision, "text": customer.reason,
        })]
        if publish_events is not None and checkpointer is None:
            publish_events(events)
        return {"reactions_by_position": [(position, customer)], "durable_events": events}


    def collect_reactions(state: SimulationState) -> dict[str, list[Customer]]:
        customers = [
            customer.model_copy(update={"profile": profiles[position]})
            for position, customer in sorted(state["reactions_by_position"], key=lambda item: item[0])
        ]
        event(logging.INFO, "graph.reactions", "succeeded", started=state["reaction_started"])
        return {"customers": customers}

    @timed_step("graph.debate", level=logging.INFO)
    def debate(state: SimulationState) -> dict[str, object]:
        rounds = state.get("debate_rounds", [])
        progress("debate", 78 + 5 * len(rounds))
        round_number = len(rounds) + 1
        input_idea = state["idea"]
        customers = state["customers"]
        chat_model = debate_chat if debate_chat is not None else fake_chat(
            mock_debate_round(input_idea, customers, round_number), DebateRound,
        )
        context = {
            "round": round_number,
            "idea": {
                "name": clean_text(input_idea.name)[:120],
                "description": clean_text(input_idea.description)[:300],
                "price_inr": input_idea.price_inr,
            },
            "panel": [
                {"persona_id": persona_id, "initial_vote": customer.decision,
                 "evidence_based_reason": clean_text(customer.reason)[:180]}
                for persona_id, customer in enumerate(customers, start=1)
            ],
            "previous_round": rounds[-1].model_dump() if rounds else None,
        }

        if calibrate:
            context["budgets_inr"] = [p.budget_inr for p in profiles]

        def generate(messages: Messages) -> DebateRound:
            output = DebateRound.model_validate(call_model(chat_model, messages))
            offer = output.better_offer
            if offer.kind == "price" and Decimal(offer.price_inr or "0") == Decimal(input_idea.price_inr):
                raise InvalidPanelOutput()
            if calibrate:
                return output.model_copy(update={"turns": [
                    DebateTurn(persona_id=turn.persona_id, text=cap, decision="NO", objection="Budget")
                    if cap else turn for turn, cap in zip(output.turns, budget_reasons, strict=True)
                ]})
            return output

        validated = invoke(
            f"debate_round_{round_number}",
            generate, ("DEBATE_V1", "AFFORDABILITY_V1") if calibrate else ("DEBATE_V1",),
            prompt_json(context), "DEBATE_RETRY_V1", InvalidPanelOutput,
        )
        events = [EventDraft(f"debate:{round_number}:{turn.persona_id}", "debate_turn", {
            "round": round_number, "persona_id": turn.persona_id, "decision": turn.decision,
            "name": customers[turn.persona_id - 1].name, "text": turn.text,
        }) for turn in validated.turns]
        if publish_events is not None and checkpointer is None:
            publish_events(events)
        return {"debate_rounds": [*rounds, validated], "durable_events": events}

    def after_debate(state: SimulationState) -> Literal["debate", "report"]:
        rounds = state["debate_rounds"]
        if len(rounds) == 1:
            return "debate"
        if len(rounds) == 2 and rounds[0].vote_vector != rounds[1].vote_vector:
            return "debate"
        return "report"

    @timed_step("graph.report", level=logging.INFO)
    def report(state: SimulationState) -> dict[str, SimulationResult]:
        progress("report", 95)
        rounds = state["debate_rounds"]
        customers = state["customers"]
        buyers = {turn.persona_id for turn in rounds[-1].turns if turn.decision == "BUY"}
        flags: list[BiasFlag] | None = None
        if calibrate and len(buyers) * 100 > 70 * len(customers):
            event(logging.INFO, "report.bias_recheck", "started")
            reviewer = bias_chat or fake_chat(BiasFlags(flags=[]), BiasFlags)

            def review(messages: Messages) -> BiasFlags:
                output = BiasFlags.model_validate(call_model(reviewer, messages))
                ids = {flag.persona_id for flag in output.flags}
                if len(ids) != len(output.flags) or not ids <= buyers:
                    raise InvalidPanelOutput()
                return output

            flags = invoke(
                "bias_recheck", review,
                ("BIAS_RECHECK_V1",), prompt_json({
                    "original_offer": [clean_text(idea.name)[:100], clean_text(idea.description)[:200], idea.price_inr],
                    "buyers": [
                        [i, profile.budget_inr, clean_text(customer.reason)[:120], turn.text[:120],
                         customer.citation.quote if customer.citation else None]
                        for i, (customer, profile, turn) in enumerate(zip(customers, profiles, rounds[-1].turns, strict=True), 1)
                        if i in buyers
                    ],
                }),
                "BIAS_RECHECK_RETRY_V1", InvalidPanelOutput,
            ).flags
        result = build_result(customers, rounds, state.get("summary"), bias_flags=flags)
        panel = result.report
        embed = objection_embed if objection_embed is not None else (
            lambda labels: [fake_embedding(label) for label in labels]
        ) if calibrate and not grounded else None
        if panel is not None and embed is not None and panel.objections and time_for(7):
            try:
                groups = group_objections(panel.objections, lambda labels: embed([clean_text(label) for label in labels]))
            except (ResearchUnavailable, ValueError, TimeoutError) as exc:
                event(logging.WARNING, "objection_embeddings", "skipped", code="OBJECTION_EMBEDDINGS_FAILED", error=exc)
            else:
                labels = [[clean_text(item.label) for item in group] for group in groups]
                names = [label[0] or "Buyer concern" for label in labels]
                names = [" ".join(name.split()[:4]) if len(name.split()) >= 2 else f"{name} concern" for name in names]
                if objection_names is not None:
                    named = invoke_optional("objection_names", objection_names, "OBJECTION_NAMES_V1",
                                            prompt_json(labels))
                    if named is not None:
                        cleaned = [clean_text(name) for name in named.names]
                        if (len(cleaned) == len(groups)
                                and len({name.casefold() for name in cleaned}) == len(groups)
                                and all(2 <= len(name.split()) <= 4 for name in cleaned)):
                            names = cleaned
                panel.objections = summarize_groups(groups, names)
        if panel is not None and quality_chat is not None:
            payload = prompt_json({
                "panel": [
                    [i, clean_text(customer.reason)[:150], clean_text(customer.citation.quote or "") if customer.citation else ""]
                    for i, customer in enumerate(result.customers, 1)
                ],
                "debate": [
                    [[turn.persona_id, clean_text(turn.objection or ""), clean_text(turn.text)[:72]]
                     for turn in round_.turns] for round_ in rounds
                ],
                "objections": [[clean_text(item.label), item.persona_ids] for item in panel.objections],
                "better_offer": [panel.better_offer.kind, clean_text(panel.better_offer.summary), panel.better_offer.price_inr],
            })
            panel.quality_check = invoke_optional("quality_judge", quality_chat, "QUALITY_JUDGE_V1", payload)
        elif panel is not None and calibrate and not grounded:
            unsupported = [
                i for i, customer in enumerate(result.customers, 1)
                if not (customer.citation and set(re.findall(r"\w{4,}", customer.reason.casefold()))
                        & set(re.findall(r"\w{4,}", (customer.citation.quote or "").casefold())))
            ]
            panel.quality_check = QualityCheck(
                reason_support=QualityScore(score=max(1, 5 - len(unsupported)), note="Mock check uses shared words."),
                objection_alignment=QualityScore(score=5, note="Mock objections come from the debate turns."),
                offer_fit=QualityScore(score=3, note="Mock offer tests an introductory discount."),
                unsupported_persona_ids=unsupported,
            )
        return {"result": result}

    trace = graph_trace("product_panel")
    graph = StateGraph(SimulationState, input_schema=SimulationInput)
    graph.add_node("research", trace.node("research", find_evidence))
    graph.add_node("personas", trace.node("personas", personas))
    graph.add_node("prepare_reactions", trace.node("prepare_reactions", prepare_reactions))
    graph.add_node("react_persona", trace.node("react_persona", react_persona), input_schema=ReactionInput)
    graph.add_node("collect_reactions", trace.node("collect_reactions", collect_reactions))
    graph.add_node("debate", trace.node("debate", debate))
    graph.add_node("report", trace.node("report", report))
    wire_panel_graph(graph, fan_out, after_debate)
    started = monotonic()
    status = "failed"
    try:
        with tracing_context(enabled=False):
            initial: SimulationInput | None = {"idea": idea}
            config: RunnableConfig = {"max_concurrency": 5}
            runner = graph.compile(checkpointer=checkpointer)
            if checkpointer is not None:
                config["configurable"] = {"thread_id": checkpoint_thread}
                restored = runner.get_state(config)
                if restored.values:
                    initial = None
                    captured_at = restored.values.get("evidence_captured_at")
                    if captured_at is not None and captured_at <= datetime.now(UTC) - timedelta(hours=24):
                        raise InsufficientEvidence()
            output = runner.invoke(initial, config=config, durability="sync" if checkpointer is not None else None)
            if save_offer_evidence is not None and output.get("offer_snapshot") is not None:
                save_offer_evidence(output["offer_snapshot"], output.get("evidence_captured_at"))
            result = output["result"]
        status = "succeeded"
        return result
    finally:
        trace.finish(status == "succeeded")
        try:
            index.close()
        finally:
            event(logging.INFO, "simulation.model_usage", status, started=started, metrics=usage.metrics())
