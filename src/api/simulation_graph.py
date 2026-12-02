import json
import logging
import os
import re
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from decimal import Decimal
from operator import add
from time import monotonic
from typing import Annotated, Literal, NotRequired, TypedDict

from groq import BadRequestError
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langchain_groq import ChatGroq
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from langsmith import tracing_context
from pydantic import ValidationError

from .model_providers import MODEL_TIMEOUT_SECONDS, FakeProvider, Messages, Model
from .model_usage import RunModelUsage
from .hybrid_search import EVIDENCE_LIMIT, MIN_RELEVANT_SOURCES, source_ref
from .prompts import CATEGORY_V1, DEBATE_RETRY_V1, DEBATE_V1, PERSONAS_BY_LENS, PERSONAS_V1, RETRY_BY_LENS, RETRY_V1
from .research import (
    Comment,
    InsufficientEvidence,
    MockResearch,
    Research,
    clean_text,
    persona_query,
    reason_query,
    resolve_category,
    sanitize_city,
    sanitize_search_phrase,
)
from .simulation import (
    BetterOffer,
    Citation,
    Customer,
    CustomerDraft,
    DebateRound,
    EvidenceSummary,
    IdeaInput,
    PersonaPanel,
    SearchPhrase,
    SimulationResult,
    build_result,
    mock_panel,
)
from .telemetry import event, timed_step

logger = logging.getLogger(__name__)


class InvalidPanelOutput(Exception):
    """The model did not produce a valid panel after retrying."""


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


def prompt_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def fake_chat(output: Model, schema: type[Model]) -> Runnable[Messages, Model]:
    return FakeProvider(output).structured(schema)


def mock_chat(idea: IdeaInput) -> Runnable[Messages, PersonaPanel]:
    return fake_chat(mock_panel(Decimal(idea.price_inr)), PersonaPanel)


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
        quote=source.text, video_url=source.video_url, is_fixture=source.is_fixture,
    ))


def validate_reason_evidence(panel: PersonaPanel, evidence: list[Comment]) -> PersonaPanel:
    available = {comment.ref for comment in evidence}
    refs = {customer.evidence_ref for customer in panel.customers}
    if len(refs) != len(panel.customers) or not refs.issubset(available):
        raise InvalidPanelOutput()
    return panel


PERSONA_LENSES = (
    "price and affordability", "reliability and convenience", "quality and experience",
    "flexibility and fit", "trust and support",
)


def validate_persona_evidence(panel: PersonaPanel, pools: list[list[Comment]]) -> PersonaPanel:
    parents = set()
    for customer, pool in zip(panel.customers, pools, strict=True):
        source = next((comment for comment in pool if comment.ref == customer.evidence_ref), None)
        if source is None:
            raise InvalidPanelOutput()
        parents.add(source_ref(source))
    if len(parents) < MIN_RELEVANT_SOURCES:
        raise InvalidPanelOutput()
    return panel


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
) -> SimulationResult:
    index = research if research is not None else MockResearch()
    retry_available = True
    usage = RunModelUsage()

    def call_model(model: Runnable[Messages, Model], messages: Messages) -> Model:
        usage.model_attempts += 1
        return model.invoke(messages, config={"callbacks": [usage]})

    @timed_step("model.structured_output")
    def invoke(
        step: str,
        operation: Callable[[Messages], Model],
        messages: Messages,
        correction: str,
        error: type[InvalidPanelOutput],
    ) -> Model:
        nonlocal retry_available
        can_retry = retry_available if step_scope is None else True
        with step_scope(step) if step_scope is not None else nullcontext():
            while True:
                try:
                    return operation(messages)
                except (OutputParserException, ValidationError, InvalidPanelOutput):
                    pass
                except BadRequestError as exc:
                    body = exc.body
                    details = body.get("error", body) if isinstance(body, dict) else None
                    code = details.get("code") if isinstance(details, dict) else None
                    if code not in ("tool_use_failed", "json_validate_failed"):
                        raise
                if not can_retry:
                    raise error() from None
                event(logging.WARNING, "model.structured_output", "retrying", code="INVALID_MODEL_OUTPUT")
                if step_scope is None:
                    retry_available = False
                can_retry = False
                messages = [*messages, HumanMessage(content=correction)]

    def progress(step: str, value: int) -> None:
        if on_node is not None:
            on_node(step, value)

    def search(category: str, description: str) -> tuple[list[Comment], list[Comment], list[list[Comment]]]:
        corpus = index.index(category)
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

    @timed_step("graph.research", level=logging.INFO)
    def find_evidence(state: SimulationState) -> dict[str, object]:
        progress("research", 0)
        input_idea = state["idea"]
        city = None
        if category_chat is None:
            category = resolve_category(input_idea)
        else:
            phrase = invoke(
                "category",
                lambda messages: SearchPhrase.model_validate(call_model(category_chat, messages)),
                [SystemMessage(content=CATEGORY_V1), HumanMessage(content=prompt_json({
                    "name": clean_text(input_idea.name), "description": clean_text(input_idea.description),
                    "target_customer": clean_text(input_idea.target_customer),
                }))],
                "Return two to five product-specific search words and the named city or null.",
                InvalidPanelOutput,
            )
            category = resolve_category(input_idea) if input_idea.category else sanitize_search_phrase(phrase.phrase)
            city = sanitize_city(phrase.city)
        search_phrase, city_search_used = category, False
        found = None
        if city is not None:
            try:
                found = search(f"{category} {city}", input_idea.description)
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
        return {"category": search_phrase, "evidence": evidence, "persona_evidence": pools, "summary": EvidenceSummary(
            search_phrase=search_phrase, city=city, city_search_used=city_search_used,
            video_count=len({comment.video_url for comment in corpus}),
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
        payload: dict[str, object] = {
            "idea": idea_data,
            "evidence": [{"source_ref": source.ref, "text": source.text} for source in evidence],
        }
        if pools:
            payload["evidence"] = {source.ref: [source_ref(source), source.text] for source in evidence}
            payload["lenses"] = [[lens, [source.ref for source in pool]]
                                 for lens, pool in zip(PERSONA_LENSES, pools, strict=True)]

        def generate(messages: Messages) -> PersonaPanel:
            panel = PersonaPanel.model_validate(call_model(chat, messages))
            if pools:
                return validate_persona_evidence(panel, pools)
            return validate_reason_evidence(panel, evidence) if grounded else panel

        panel = invoke(
            "personas",
            generate,
            [SystemMessage(content=PERSONAS_BY_LENS if pools else PERSONAS_V1),
             HumanMessage(content=prompt_json(payload))],
            RETRY_BY_LENS if pools else RETRY_V1,
            InvalidPanelOutput,
        )
        return {"panel": panel}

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
        fallback = iter(index.retrieve([
            reason_query(customer.reason) or state["category"] for customer in unanchored
        ]) if unanchored else [])
        inputs: list[ReactionInput] = []
        for position, customer in enumerate(panel.customers):
            if customer.evidence_ref is None:
                pool = next(fallback, [])
                if not pool:
                    raise InsufficientEvidence()
                source = pool[0]
            else:
                matched_source = evidence.get(customer.evidence_ref)
                if matched_source is None:
                    event(logging.DEBUG, "reactions.citation", "failed", code="UNKNOWN_EVIDENCE_REF",
                          evidence_ref=customer.evidence_ref)
                    raise InvalidCitationOutput()
                source = matched_source
            inputs.append({"position": position, "customer": customer, "source": source})
        return {"reaction_inputs": inputs, "reaction_started": started}

    def fan_out(state: SimulationState) -> list[Send]:
        return [Send("react_persona", reaction) for reaction in state["reaction_inputs"]]

    @timed_step("graph.reactions.persona")
    def react_persona(state: ReactionInput) -> dict[str, list[tuple[int, Customer]]]:
        source = state["source"]
        event(logging.DEBUG, "reactions.citation", "bound", evidence_ref=source.ref)
        return {"reactions_by_position": [
            (state["position"], bind_citation(state["customer"], source)),
        ]}

    def collect_reactions(state: SimulationState) -> dict[str, list[Customer]]:
        customers = [customer for _, customer in sorted(state["reactions_by_position"], key=lambda item: item[0])]
        event(logging.INFO, "graph.reactions", "succeeded", started=state["reaction_started"])
        return {"customers": customers}

    @timed_step("graph.debate", level=logging.INFO)
    def debate(state: SimulationState) -> dict[str, list[DebateRound]]:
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

        def generate(messages: Messages) -> DebateRound:
            output = DebateRound.model_validate(call_model(chat_model, messages))
            offer = output.better_offer
            if offer.kind == "price" and Decimal(offer.price_inr or "0") == Decimal(input_idea.price_inr):
                raise InvalidPanelOutput()
            return output

        validated = invoke(
            f"debate_round_{round_number}",
            generate, [SystemMessage(content=DEBATE_V1), HumanMessage(content=prompt_json(context))],
            DEBATE_RETRY_V1, InvalidPanelOutput,
        )
        return {"debate_rounds": [*rounds, validated]}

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
        return {"result": build_result(state["customers"], state["debate_rounds"], state.get("summary"))}

    graph = StateGraph(SimulationState, input_schema=SimulationInput)
    graph.add_node("research", find_evidence)
    graph.add_node("personas", personas)
    graph.add_node("prepare_reactions", prepare_reactions)
    graph.add_node("react_persona", react_persona, input_schema=ReactionInput)
    graph.add_node("collect_reactions", collect_reactions)
    graph.add_node("debate", debate)
    graph.add_node("report", report)
    graph.add_edge(START, "research")
    graph.add_edge("research", "personas")
    graph.add_edge("personas", "prepare_reactions")
    graph.add_conditional_edges("prepare_reactions", fan_out, ["react_persona"])
    graph.add_edge("react_persona", "collect_reactions")
    graph.add_edge("collect_reactions", "debate")
    graph.add_conditional_edges("debate", after_debate)
    graph.add_edge("report", END)
    started = monotonic()
    status = "failed"
    try:
        with tracing_context(enabled=False):
            initial: SimulationInput = {"idea": idea}
            config: RunnableConfig = {"max_concurrency": 5}
            result = graph.compile().invoke(initial, config=config)["result"]
        status = "succeeded"
        return result
    finally:
        try:
            index.close()
        finally:
            event(logging.INFO, "simulation.model_usage", status, started=started, metrics=usage.metrics())
