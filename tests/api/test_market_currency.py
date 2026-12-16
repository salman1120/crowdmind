"""Market-local price regression coverage from submission through exports."""

import csv
import json
import os
from decimal import Decimal
from io import BytesIO, StringIO
from uuid import uuid4

import psycopg
import pytest
from langchain_core.runnables import RunnableLambda
from pypdf import PdfReader

from scripts.backtest_launches import Brief, FrozenEvidence
from src.api.core.rate_limit import UpstashRateLimiter
from src.api.main import app
from src.api.schemas.product import (
    BiasFlags,
    Customer,
    CustomerDraft,
    IdeaInput,
    LaunchOutlook,
    PersonaAnswer,
    PersonaAnswers,
    PersonaPanel,
    QualityCheck,
    QualityScore,
)
from src.api.simulation.debate import mock_debate_round
from src.api.simulation.simulation_graph import run_simulation
from src.api.storage.migrate import migrate
from src.api.storage.response_cache import response_key
from src.api.storage.runs import get_store, result_from_row
from tests.api.test_auth_runs import auth_client  # noqa: F401
from tests.api.test_simulate import wait_for_run

IDEA = {"name": "Lunch Club", "description": "Weekday meal delivery", "target_customer": "Office workers"}
FACTS = ["Reliable weekday delivery.", "Consistent portions.", "Vegetarian food.",
         "Meals arrive hot.", "The kitchen is nearby."]


@pytest.mark.parametrize(("market", "currency", "field", "price", "symbol", "suggested"), [
    ("United States", "USD", "price_usd", "19.99", "$", "17.99"),
    ("India", "INR", "price_inr", "1799.00", "₹", "1619.10"),
])
def test_market_price_validation_and_report(
    auth_client, monkeypatch, market, currency, field, price, symbol, suggested,  # noqa: F811
) -> None:
    client, keys = auth_client
    user = uuid4()
    if dsn := os.getenv("CROWDMIND_TEST_DATABASE_URL"):
        monkeypatch.setenv("DATABASE_URL", dsn)
        monkeypatch.delitem(app.dependency_overrides, get_store)
        migrate()
        with psycopg.connect(dsn) as conn:
            conn.execute("INSERT INTO auth.users (id) VALUES (%s)", (user,))
    headers = keys.bearer_headers(user)
    monkeypatch.setenv("REPORT_SHARE_SECRET", "test-signing-key-for-market-currency")
    monkeypatch.setattr(UpstashRateLimiter, "check_share", lambda *_args, **_kwargs: None)
    payload = {**IDEA, "market": market}
    other = "price_inr" if field == "price_usd" else "price_usd"
    for prices in ({}, {field: "0"}, {field: "1.234"}, {other: "50"}, {field: price, other: "1000"}):
        invalid = client.post("/simulate", headers=headers, json={**payload, **prices})
        assert invalid.status_code == 422
    accepted = client.post("/simulate", headers=headers, json={**payload, field: price})
    assert accepted.status_code == 202
    run_id = accepted.json()["runId"]
    saved = wait_for_run(client, run_id, headers)
    assert saved["status"] == "succeeded"
    assert saved["idea"][field] == price and other not in saved["idea"]
    assert saved["result"]["report"]["better_offer"][field] == suggested
    assert other not in saved["result"]["report"]["better_offer"]
    assert saved["display_price"] == symbol + price
    history = client.get("/runs", headers=headers).json()["items"]
    assert history[0]["display_price"] == symbol + price
    assert csv_price(client.get(f"/runs/{run_id}/export/csv", headers=headers).text) == symbol + suggested
    pdf = client.get(f"/runs/{run_id}/export/pdf", headers=headers)
    assert pdf.status_code == 200
    assert symbol + suggested in pdf_text(pdf.content)

    link = client.post(f"/runs/{run_id}/share", headers=headers)
    assert link.status_code == 201
    shared = client.post("/shared/report", json={"token": link.json()["token"]})
    assert shared.status_code == 200
    assert shared.json()["report"]["better_offer"][field] == suggested

    rerun = client.post(f"/runs/{run_id}/test-offer", headers=headers)
    assert rerun.status_code == 202
    revised = wait_for_run(client, rerun.json()["runId"], headers)
    assert revised["status"] == "succeeded"
    assert revised["idea"][field] == suggested and other not in revised["idea"]
    if dsn:
        with psycopg.connect(dsn) as conn:
            assert conn.execute("SELECT 1 FROM private.run_jobs WHERE run_id = %s", (run_id,)).fetchone() is None
            stored = conn.execute("SELECT price_inr, price_usd FROM private.runs WHERE id = %s", (run_id,)).fetchone()
            assert stored == ((None, Decimal(price)) if currency == "USD" else (Decimal(price), None))


def csv_price(content: str) -> str:
    rows = list(csv.DictReader(StringIO(content.lstrip("\ufeff"))))
    assert len(rows) == 5
    return rows[0]["suggested_price"]


def pdf_text(content: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)


@pytest.mark.parametrize(("market", "field", "currency"), [
    ("United States", "price_usd", "USD"),
    ("India", "price_inr", "INR"),
])
def test_model_steps_use_the_local_price(market, field, currency) -> None:
    idea = IdeaInput.model_validate({**IDEA, "market": market, field: "49.99", "category": "meal delivery"})
    brief = Brief(id=currency, market=market, category="meal delivery", proposal=idea.description,
                  customer=idea.target_customer, launch_price=f"{currency} 49.99", price_inr=4000, facts=FACTS)
    calls = {}

    def payload(step, messages):
        raw = messages[1].content
        assert ("price_inr" if currency == "USD" else "price_usd") not in raw
        if currency == "USD":
            assert "INR" not in messages[0].content
            assert "₹" not in raw
        data = json.loads(raw)
        calls.setdefault(step, []).append(data)
        return data

    def personas(messages):
        evidence = payload("personas", messages)["evidence"]
        return PersonaPanel(customers=[
            CustomerDraft(name=f"Customer {i}", decision="BUY", reason=row["text"], evidence_ref=row["source_ref"])
            for i, row in enumerate(evidence[:5], 1)
        ])

    def vote(messages):
        rows = payload("vote", messages)["personas"]
        return PersonaAnswers(answers=[
            PersonaAnswer(persona_id=row[0], decision="BUY", reason=row[-1]) for row in rows
        ])

    def debate(messages):
        data = payload("debate", messages)
        customers = [Customer(name=f"Customer {row['persona_id']}", decision=row["initial_vote"],
                              reason=row["evidence_based_reason"]) for row in data["panel"]]
        return mock_debate_round(idea, customers, data["round"])

    def bias(messages):
        payload("bias", messages)
        return BiasFlags(flags=[])

    def judge(messages):
        payload("judge", messages)
        score = QualityScore(score=5, note="Supported by the available evidence.")
        return QualityCheck(reason_support=score, objection_alignment=score, offer_fit=score, unsupported_persona_ids=[])

    def outlook(messages):
        payload("outlook", messages)
        return LaunchOutlook(percent=50, reason="Mixed adoption signals.")

    report = run_simulation(
        idea, RunnableLambda(personas), grounded=True, calibrate=True, research=FrozenEvidence(brief),
        answer_chat=RunnableLambda(vote), debate_chat=RunnableLambda(debate), bias_chat=RunnableLambda(bias),
        quality_chat=RunnableLambda(judge), outlook_chat=RunnableLambda(outlook),
    )
    assert calls["personas"][0]["idea"][field] == "49.99"
    assert calls["vote"][0]["price_context"]["currency"] == currency
    assert calls["vote"][0]["idea"][-1] == "49.99"
    assert calls["debate"][0]["idea"][field] == "49.99"
    assert calls["debate"][1]["previous_round"]["better_offer"][field] == "44.99"
    assert calls["bias"][0]["original_offer"][-1] == "49.99"
    assert calls["judge"][0]["original_offer"] == {"price": "49.99", "currency": currency}
    assert calls["judge"][0]["better_offer"][-1] == "44.99"
    assert calls["outlook"][0]["original_price"] == calls["outlook"][0]["brief"][field] == "49.99"
    assert report.launch_outlook and report.report and report.report.quality_check
    budgets = [getattr(customer.profile, "budget_usd" if currency == "USD" else "budget_inr")
               for customer in report.customers]
    fits = sum(budget >= Decimal("44.99") for budget in budgets)
    expected_summary = f"The revised price fits {fits} of 5 simulated budgets"
    assert report.report.better_offer.summary == calls["judge"][0]["better_offer"][1] == expected_summary

    saved = report.model_dump()
    saved["report"]["better_offer"]["summary"] = "Every panelist can afford this offer and it protects profit."
    restored = result_from_row({"payload": saved, field: "49.99"})
    assert restored.report and restored.report.better_offer.summary == expected_summary


def test_cache_keys_distinguish_local_currencies_and_normalize_price() -> None:
    india = IdeaInput.model_validate({**IDEA, "price_inr": "20"})
    us = IdeaInput.model_validate({**IDEA, "market": "United States", "price_usd": "20"})
    same_us_price = us.model_copy(update={"price_usd": "20.00"})
    assert response_key(india, False, None) != response_key(us, False, None)
    assert response_key(us, False, None) == response_key(same_us_price, False, None)


@pytest.mark.skipif(not os.getenv("CROWDMIND_TEST_DATABASE_URL"), reason="requires disposable PostgreSQL")
def test_historical_us_report_with_both_prices(auth_client, monkeypatch) -> None:  # noqa: F811
    from psycopg.types.json import Jsonb

    client, keys = auth_client
    user = uuid4()
    dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.delitem(app.dependency_overrides, get_store)
    monkeypatch.setenv("REPORT_SHARE_SECRET", "test-signing-key-for-market-currency")
    monkeypatch.setattr(UpstashRateLimiter, "check_share", lambda *_args, **_kwargs: None)
    migrate()
    with psycopg.connect(dsn) as conn:
        conn.execute("INSERT INTO auth.users (id) VALUES (%s)", (user,))
    headers = keys.bearer_headers(user)
    run_id = client.post("/simulate", headers=headers, json={**IDEA, "price_inr": "2000.00"}).json()["runId"]
    saved = wait_for_run(client, run_id, headers)["result"]
    report = saved["report"]
    report["better_offer"]["summary"] = "Try a lower introductory price of ₹1,800."
    with psycopg.connect(dsn) as conn:
        conn.execute("UPDATE private.runs SET price_usd = 20 WHERE id = %s", (run_id,))
        conn.execute("UPDATE private.reports SET payload = %s WHERE run_id = %s", (Jsonb(saved), run_id))

    saved = client.get(f"/runs/{run_id}", headers=headers).json()
    assert saved["idea"]["price_usd"] == "20.00" and "price_inr" not in saved["idea"]
    offer = saved["result"]["report"]["better_offer"]
    assert offer["price_usd"] == "18.00" and "price_inr" not in offer
    assert offer["summary"] == "Try a lower introductory price of $18.00."
    assert csv_price(client.get(f"/runs/{run_id}/export/csv", headers=headers).text) == "$18.00"
    assert "$18.00" in pdf_text(client.get(f"/runs/{run_id}/export/pdf", headers=headers).content)

    link = client.post(f"/runs/{run_id}/share", headers=headers).json()["token"]
    shared = client.post("/shared/report", json={"token": link}).json()
    assert shared["report"]["better_offer"] == offer
    rerun = client.post(f"/runs/{run_id}/test-offer", headers=headers)
    assert rerun.status_code == 202
    revised = wait_for_run(client, rerun.json()["runId"], headers)
    assert revised["idea"]["price_usd"] == "18.00"
