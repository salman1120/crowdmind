import json
import logging
import os
import re
from collections.abc import Callable
from decimal import Decimal
from typing import NotRequired, TypedDict, TypeVar

from groq import BadRequestError
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.runnables import Runnable
from langchain_groq import ChatGroq
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import BaseModel, ValidationError

from .prompts import CATEGORY_V1, PERSONAS_V1, RETRY_V1
from .research import (
    Comment,
    InsufficientEvidence,
    MockResearch,
    Research,
    clean_text,
    persona_query,
    resolve_category,
    sanitize_city,
    reason_query,
    sanitize_search_phrase,
)
from .simulation import (
    Citation,
    Customer,
    CustomerDraft,
    EvidenceSummary,
    IdeaInput,
    PersonaPanel,
    SearchPhrase,
    SimulationResult,
    mock_panel,
    wilson_confidence_range,
)
from .telemetry import event, timed_step

logger = logging.getLogger(__name__)


class InvalidPanelOutput(Exception):
    """The model did not produce a valid panel after retrying."""


class InvalidCitationOutput(InvalidPanelOutput):
    """A customer could not be bound to the evidence comment behind its reason."""


class SimulationState(TypedDict):
    idea: IdeaInput
    category: NotRequired[str]
    evidence: NotRequired[list[Comment]]
    summary: NotRequired[EvidenceSummary]
    panel: NotRequired[PersonaPanel]
    result: NotRequired[SimulationResult]


Model = TypeVar("Model", bound=BaseModel)
Messages = list[BaseMessage]


def fake_chat(output: Model, schema: type[Model]) -> Runnable[Messages, Model]:
    return FakeListChatModel(responses=[output.model_dump_json()]) | PydanticOutputParser(
        pydantic_object=schema
    )


def mock_chat(idea: IdeaInput) -> Runnable[Messages, PersonaPanel]:
    return fake_chat(mock_panel(Decimal(idea.price_inr)), PersonaPanel)


def live_model() -> ChatGroq:
    return ChatGroq(
        model=os.environ.get("GROQ_MODEL") or "openai/gpt-oss-20b",
        temperature=0,
        timeout=15,
        max_retries=0,
    )


def live_structured(model: ChatGroq, schema: type[Model]) -> Runnable[Messages, Model]:
    if model.model_name in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}:
        return model.with_structured_output(schema, method="json_schema")
    return model.with_structured_output(schema)


def bind_citation(customer: CustomerDraft, source: Comment) -> Customer:
    return Customer(**customer.model_dump(), citation=Citation(
        quote=source.text, video_url=source.video_url, is_fixture=source.is_fixture,
        source_expires_at=source.source_expires_at,
    ))


def validate_reason_evidence(panel: PersonaPanel, evidence: list[Comment]) -> PersonaPanel:
    available = {comment.ref for comment in evidence}
    refs = {customer.evidence_ref for customer in panel.customers}
    if len(refs) != len(panel.customers) or not refs.issubset(available):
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
) -> SimulationResult:
    index = research if research is not None else MockResearch()
    retry_available = True

    @timed_step("model.structured_output")
    def invoke(
        operation: Callable[[Messages], Model],
        messages: Messages,
        correction: str,
        error: type[InvalidPanelOutput],
    ) -> Model:
        nonlocal retry_available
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
            if not retry_available:
                raise error() from None
            event(logging.WARNING, "model.structured_output", "retrying", code="INVALID_MODEL_OUTPUT")
            retry_available = False
            messages = [*messages, HumanMessage(content=correction)]

    def progress(step: str, value: int) -> None:
        if on_node is not None:
            on_node(step, value)

    def search(category: str, description: str) -> tuple[list[Comment], list[Comment]]:
        corpus = index.index(category)
        evidence_batches = index.retrieve([persona_query(category, description)], limit=12)
        if not corpus or len(evidence_batches) != 1 or not evidence_batches[0]:
            raise InsufficientEvidence()
        if grounded and len(evidence_batches[0]) < 5:
            event(logging.DEBUG, "personas.evidence", "failed", code="TOO_FEW_DISTINCT_MATCHES")
            raise InsufficientEvidence()
        return corpus, evidence_batches[0]

    def find_evidence(state: SimulationState) -> dict[str, object]:
        progress("research", 0)
        input_idea = state["idea"]
        city = None
        if category_chat is None:
            category = resolve_category(input_idea)
        else:
            phrase = invoke(
                lambda messages: SearchPhrase.model_validate(category_chat.invoke(messages)),
                [SystemMessage(content=CATEGORY_V1), HumanMessage(content=json.dumps({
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
        corpus, evidence = found if found is not None else search(category, input_idea.description)
        # Free-text comments often write the city in lowercase, so count whole-word mentions in any case.
        mention = re.compile(rf"\b{re.escape(city)}\b", re.IGNORECASE) if city else None
        city_mentions = sum(bool(mention.search(comment.text)) for comment in evidence) if mention else 0
        logger.debug(
            "[CM] step=research.evidence_scope city_search_used=%s city_mentions=%d evidence_count=%d",
            city_search_used, city_mentions, len(evidence),
        )
        return {"category": search_phrase, "evidence": evidence, "summary": EvidenceSummary(
            search_phrase=search_phrase, city=city, city_search_used=city_search_used,
            video_count=len({comment.video_url for comment in corpus}),
            comment_count=len(evidence), city_mentions=city_mentions,
        )}

    def personas(state: SimulationState) -> dict[str, PersonaPanel]:
        progress("personas", 33)
        idea_data = state["idea"].model_dump(exclude={"category"})
        idea_data = {key: clean_text(value) if key != "price_inr" else value
                     for key, value in idea_data.items()}
        idea_data["category"] = state["category"]
        def generate(messages: Messages) -> PersonaPanel:
            panel = PersonaPanel.model_validate(chat.invoke(messages))
            return validate_reason_evidence(panel, state["evidence"]) if grounded else panel

        panel = invoke(
            generate,
            [SystemMessage(content=PERSONAS_V1), HumanMessage(content=json.dumps({
                "idea": idea_data, "evidence": [{"source_ref": source.ref, "text": source.text}
                                        for source in state["evidence"]],
            }))],
            RETRY_V1,
            InvalidPanelOutput,
        )
        return {"panel": panel}

    def reactions(state: SimulationState) -> dict[str, SimulationResult]:
        progress("initial_votes", 66)
        panel = state["panel"]
        evidence = {comment.ref: comment for comment in state["evidence"]}
        # The citation is the comment each reason was written from, copied server-side.
        unanchored = [customer for customer in panel.customers if customer.evidence_ref is None]
        if grounded and unanchored:
            raise InvalidCitationOutput()
        fallback = iter(index.retrieve([
            reason_query(customer.reason) or state["category"] for customer in unanchored
        ]) if unanchored else [])
        customers = []
        for customer in panel.customers:
            if customer.evidence_ref is None:
                pool = next(fallback, [])
                if not pool:
                    raise InsufficientEvidence()
                source = pool[0]
            else:
                source = evidence.get(customer.evidence_ref)
                if source is None:
                    event(
                        logging.DEBUG, "reactions.citation", "failed", code="UNKNOWN_EVIDENCE_REF",
                        customer_name=clean_text(customer.name)[:80], evidence_ref=customer.evidence_ref,
                    )
                    raise InvalidCitationOutput()
            event(
                logging.DEBUG, "reactions.citation", "bound",
                customer_name=clean_text(customer.name)[:80], evidence_ref=source.ref,
            )
            customers.append(bind_citation(customer, source))
        buyers = sum(customer.decision == "BUY" for customer in customers)
        return {"result": SimulationResult(
            customers=customers,
            buyPercent=100 * buyers // len(customers),
            confidence_range=wilson_confidence_range(buyers, len(customers)),
            evidence=state.get("summary"),
        )}

    graph = StateGraph(SimulationState)
    graph.add_node("research", find_evidence)
    graph.add_node("personas", personas)
    graph.add_node("reactions", reactions)
    graph.add_edge(START, "research")
    graph.add_edge("research", "personas")
    graph.add_edge("personas", "reactions")
    graph.add_edge("reactions", END)
    try:
        with tracing_context(enabled=False):
            return graph.compile().invoke({"idea": idea})["result"]
    finally:
        index.close()
