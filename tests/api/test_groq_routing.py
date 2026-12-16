import json
import logging
from io import BytesIO
from time import monotonic
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage
from langchain_groq import ChatGroq

from src.api.providers import groq_routing
from src.api.providers import model_providers
from src.api.providers.groq_budget import GroqBudget, reset_ms
from src.api.providers.groq_routing import FAST_MODEL, REASONING_MODEL, GroqRouting
from src.api.providers.model_providers import GeminiProvider, GroqProvider
from src.api.observability.model_usage import RunModelUsage, current_usage
from src.api.schemas.product import DebateRound, SearchPhrase, USDebateRound


def make_model(name, dispatched):
    def create(**kwargs):
        dispatched.append((name, kwargs["max_completion_tokens"]))
        return SimpleNamespace(
            headers={"x-ratelimit-remaining-tokens": "6000", "x-ratelimit-reset-tokens": "7.66s",
                     "x-ratelimit-limit-tokens": "8000"},
            parse=lambda: {
                "choices": [{"message": {"role": "assistant", "content": '{"phrase":"tiffin lunches","city":null}'},
                             "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 91, "completion_tokens": 20, "total_tokens": 111},
            },
        )

    return ChatGroq(api_key="fake", model=name, max_retries=0,
                    client=SimpleNamespace(with_raw_response=SimpleNamespace(create=create)))


@pytest.fixture
def use_fake_tokenizer(monkeypatch):
    monkeypatch.setattr(groq_routing.tiktoken, "get_encoding",
                        lambda _name: SimpleNamespace(encode_ordinary=lambda _text: [1] * 400))


@pytest.mark.parametrize("model_name", [FAST_MODEL, REASONING_MODEL])
@pytest.mark.parametrize("schema,price_field", [(DebateRound, "price_inr"), (USDebateRound, "price_usd")])
def test_groq_requests_strict_product_debate_schema(model_name, schema, price_field):
    response = {
        "turns": [
            {"persona_id": i, "text": "I would try it.", "decision": "BUY", "objection": None}
            for i in range(1, 6)
        ],
        "better_offer": {"kind": "plan", "summary": "Include a one-week trial.", price_field: None},
    }

    def create(**kwargs):
        json_schema = kwargs["response_format"]["json_schema"]
        assert json_schema["strict"] is True
        output_schema = json_schema["schema"]
        turn = output_schema["properties"]["turns"]["items"]
        offer = output_schema["properties"]["better_offer"]
        for obj in (output_schema, turn, offer):
            assert obj["additionalProperties"] is False
            assert set(obj["required"]) == set(obj["properties"])
        assert turn["properties"]["persona_id"]["type"] == "integer"
        assert price_field in offer["properties"]
        return {"choices": [{"message": {"role": "assistant", "content": json.dumps(response)},
                             "finish_reason": "stop"}]}

    model = ChatGroq(api_key="fake", model=model_name, max_retries=0, client=SimpleNamespace(create=create))
    result = GroqProvider(model).structured(schema).invoke([HumanMessage(content="Synthetic debate")])
    assert [turn.persona_id for turn in result.turns] == [1, 2, 3, 4, 5]


def test_routes_by_phase_caps_completion_and_spends_one_held_retry(use_fake_tokenizer, caplog):
    events = []
    dispatched = []

    class Ledger(GroqBudget):
        def command(self, model, action, *args, **kwargs):
            events.append((model, action, args, kwargs))
            return 0

    caplog.set_level(logging.INFO, logger="src.api")
    provider = GroqRouting(make_model(FAST_MODEL, dispatched), make_model(REASONING_MODEL, dispatched),
                           None, monotonic() + 85, Ledger())
    messages = [HumanMessage(content="secret synthetic idea text")]
    fast = provider.structured(SearchPhrase)
    reasoning = provider.structured(SearchPhrase, reasoning=True)
    with provider.step("category"):
        assert fast.invoke(messages).phrase == "tiffin lunches"
        assert fast.invoke([*messages, HumanMessage(content="Try again")]).phrase == "tiffin lunches"
    with provider.step("debate_round_1"):
        assert reasoning.invoke(messages).phrase == "tiffin lunches"
    assert dispatched == [(FAST_MODEL, 120), (FAST_MODEL, 120), (REASONING_MODEL, 800)]
    assert [(model, action) for model, action, *_ in events] == [
        (FAST_MODEL, "reserve"), (FAST_MODEL, "settle"), (FAST_MODEL, "claim"), (FAST_MODEL, "settle"),
        (REASONING_MODEL, "reserve"), (REASONING_MODEL, "settle"), (REASONING_MODEL, "release"),
    ]
    assert events[0][2][-2:] == (600, 2)
    settles = [item for item in events if item[1] == "settle"]
    assert all(item[2][-1] == 111 and item[3]["remaining"] == 6000 and item[3]["reset"] == 7660
               for item in settles)
    assert "secret synthetic idea text" not in caplog.text
    assert "prompt_tokens=91 completion_tokens=20 total_tokens=111" in caplog.text


@pytest.mark.parametrize("blocked", [{FAST_MODEL}, {FAST_MODEL, REASONING_MODEL}])
def test_budget_pressure_routes_before_dispatch_to_other_groq_then_gemini(blocked, use_fake_tokenizer, monkeypatch):
    order = []
    dispatched = []

    class Ledger(GroqBudget):
        def command(self, model, action, *_args, **_kwargs):
            if action == "reserve":
                order.append(model)
                return 60 if model in blocked else 0
            return 0

    payload = json.dumps({
        "candidates": [{"content": {"parts": [{"text": '{"phrase":"gemini result","city":null}'}]}}],
        "usageMetadata": {"promptTokenCount": 42, "candidatesTokenCount": 14, "thoughtsTokenCount": 4},
    }).encode()
    monkeypatch.setattr(model_providers, "urlopen", lambda *_args, **_kwargs: BytesIO(payload))
    provider = GroqRouting(make_model(FAST_MODEL, dispatched), make_model(REASONING_MODEL, dispatched),
                           GeminiProvider("fake-key"), monotonic() + 85, Ledger())
    provider.provider.budget_wait_remaining = 0
    usage = RunModelUsage()
    token = current_usage.set(usage)
    try:
        with provider.step("category"):
            result = provider.structured(SearchPhrase).invoke([HumanMessage(content="synthetic")])
    finally:
        current_usage.reset(token)
    stats = usage.snapshot(mock=False, duration_ms=123)
    assert stats.model_calls == stats.calls_with_usage == 1
    assert stats.steps[0].step == "category"
    assert order == [FAST_MODEL, REASONING_MODEL]
    if REASONING_MODEL in blocked:
        assert result.phrase == "gemini result" and not dispatched
        assert stats.gemini_used and stats.steps[0].provider == "gemini"
        assert (stats.input_tokens, stats.output_tokens) == (42, 18)
    else:
        assert result.phrase == "tiffin lunches" and dispatched == [(REASONING_MODEL, 120)]
        assert not stats.gemini_used and stats.steps[0].model == REASONING_MODEL
        assert (stats.input_tokens, stats.output_tokens) == (91, 20)


@pytest.mark.parametrize(("available_after", "seconds_left", "wait", "gemini_used"), [
    (4, 85, 4, False),
    (100, 85, 20, True),
    (100, 16, 0, True),
])
def test_budget_waits_for_groq_within_run_and_fallback_deadlines(
    available_after, seconds_left, wait, gemini_used, monkeypatch, use_fake_tokenizer,
):
    sleeps = []
    dispatched = []
    start = monotonic()
    monkeypatch.setattr(model_providers, "monotonic", lambda: start + sum(sleeps))
    monkeypatch.setattr(model_providers, "sleep", sleeps.append)

    class Ledger(GroqBudget):
        def command(self, model, action, *_args, **_kwargs):
            return 60 if action == "reserve" and sum(sleeps) < available_after else 0

    payload = json.dumps({"candidates": [{"content": {"parts": [
        {"text": '{"phrase":"gemini result","city":null}'},
    ]}}]}).encode()
    monkeypatch.setattr(model_providers, "urlopen", lambda *_args, **_kw: BytesIO(payload))
    routing = GroqRouting(make_model(FAST_MODEL, dispatched), make_model(REASONING_MODEL, dispatched),
                          GeminiProvider("fake-key"), start + seconds_left, Ledger())
    call = routing.structured(SearchPhrase)
    with routing.step("category"):
        result = call.invoke([HumanMessage(content="Synthetic")])
    assert sum(sleeps) == wait
    assert routing.provider.budget_wait_remaining == 20 - wait
    assert (result.phrase == "gemini result") is gemini_used
    assert bool(dispatched) is not gemini_used
    if wait == 20:
        with routing.step("category"):
            call.invoke([HumanMessage(content="Another step")])
        assert sum(sleeps) == 20


@pytest.mark.parametrize(("header", "milliseconds"), [("1m2.5s", 60_000), ("2s50ms", 2050), ("bad", 60_000)])
def test_reset_header(header, milliseconds):
    assert reset_ms(header) == milliseconds


@pytest.mark.parametrize("queued", [False, True])
def test_late_reservation_refunds_undispatched_debit_and_hold(queued, monkeypatch, use_fake_tokenizer):
    now = 0
    entries = set()
    dispatched = []

    class Ledger(GroqBudget):
        def command(self, model, action, debit="", hold="", *_args, **_kwargs):
            nonlocal now
            if action == "reserve":
                entries.update(item for item in (debit, hold) if item)
                now = 86
            elif action == "release":
                entries.difference_update((debit, hold))
            return 0

    monkeypatch.setattr(groq_routing, "monotonic", lambda: now)
    monkeypatch.setattr(model_providers, "monotonic", lambda: now)
    router = GroqRouting(make_model(FAST_MODEL, dispatched), make_model(REASONING_MODEL, dispatched),
                         None, 85, Ledger(), queued=queued)
    with router.step("category"), pytest.raises(TimeoutError):
        router.structured(SearchPhrase).invoke([HumanMessage(content="Synthetic")])
    assert not dispatched and not entries


def test_live_admission_never_requires_more_than_one_full_token_window() -> None:
    from src.api.providers.groq_budget import MINUTE_LIMIT
    from src.api.providers.groq_routing import live_run_budget

    allocation = live_run_budget("product", FAST_MODEL, REASONING_MODEL)
    assert 0 < allocation[FAST_MODEL] <= MINUTE_LIMIT
    assert 0 < allocation[REASONING_MODEL] <= MINUTE_LIMIT
