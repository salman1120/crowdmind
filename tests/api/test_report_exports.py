import csv
import os
from io import BytesIO, StringIO
from uuid import uuid4

import psycopg
import pytest
from pypdf import PdfReader

from src.api import main
from src.api.core import rate_limit
from src.api.simulation import execution
from src.api.storage.migrate import migrate
from src.api.storage.report_exports import report_csv, report_pdf, source_url
from src.api.storage.runs import get_store
from src.api.schemas.product import Citation, IdeaInput, SimulationResult
from src.api.simulation.simulation_graph import mock_chat, run_simulation
from tests.api.test_auth_runs import IDEA, auth_client  # noqa: F401
from tests.api.test_simulate import wait_for_run

FOUNDER_QUOTE = "Private supplier research recorded that lunch delivery was often too late."
SOURCE_URL = "https://www.youtube.com/watch?v=Fixture0001"


def product_fixture():
    idea = IdeaInput.model_validate(IDEA)
    result = run_simulation(idea, mock_chat(idea))
    result.customers[0].name = "Mira & Co."
    result.customers[0].citation = Citation(quote=FOUNDER_QUOTE, video_url="", source="founder")
    result.customers[1].citation = Citation(quote="I need lunches before my next meeting.", video_url=SOURCE_URL)
    assert result.report is not None
    result.report.better_offer.summary = "Offer an earlier delivery window."
    return result


def test_product_exports_include_tally_links_and_formula_safe_rows() -> None:
    result = product_fixture()
    result.customers[0].reason = " \ufeff=1+1"
    assert result.report is not None
    initial = result.report.initial_votes[0]
    result.customers[0].decision = "NO" if initial == "BUY" else "BUY"

    pdf = PdfReader(BytesIO(report_pdf("लंच क्लब & Co.", result)))
    text = "\n".join(page.extract_text() for page in pdf.pages)
    for phrase in ("Purchase intent", "Before debate", "After debate", "Confidence range",
                   "Objections", "Better offer", "Citations", FOUNDER_QUOTE, "Mira & Co."):
        assert phrase in text
    links = [annotation.get_object()["/A"]["/URI"] for page in pdf.pages for annotation in page.get("/Annots", [])]
    assert links == [SOURCE_URL]
    assert not source_url(Citation(quote="", video_url="javascript:alert(1)"))
    assert not source_url(Citation(quote="", video_url="https://user:secret@example.test/source"))

    rows = list(csv.DictReader(StringIO(report_csv(result).decode("utf-8-sig"), newline="")))
    assert len(rows) == 5 and [row["persona_id"] for row in rows] == ["1", "2", "3", "4", "5"]
    assert (rows[0]["initial_vote"], rows[0]["final_vote"]) == (initial, result.customers[0].decision)
    assert rows[0]["reason"] == "' \ufeff=1+1" and rows[0]["citation_quote"] == FOUNDER_QUOTE
    assert rows[1]["citation_url"] == SOURCE_URL


def test_exports_older_report_with_retired_evidence() -> None:
    saved = product_fixture().model_dump(mode="json")
    assert "has_play_store" not in saved["evidence"] and "has_dataset" not in saved["evidence"]
    saved["evidence"].update(has_play_store=True, has_dataset=True)
    quote = "An excerpt from the earlier report."
    saved["customers"][0]["citation"] = {"source": "dataset", "quote": quote, "video_url": ""}
    saved["customers"][1]["citation"]["source"] = "play_store"

    result = SimulationResult.model_validate(saved)
    assert result.evidence is not None and result.evidence.has_play_store and result.evidence.has_dataset
    new_summary = result.evidence.without_legacy_flags().model_dump()
    assert "has_play_store" not in new_summary and "has_dataset" not in new_summary

    rows = list(csv.DictReader(StringIO(report_csv(result).decode("utf-8-sig"))))
    assert rows[0]["citation_quote"] == quote
    assert [row["citation_url"] for row in rows[:2]] == ["", ""]

    pdf = PdfReader(BytesIO(report_pdf("Earlier report", result)))
    assert "Earlier source" in "\n".join(page.extract_text() for page in pdf.pages)
    assert not any(page.get("/Annots") for page in pdf.pages)


@pytest.mark.parametrize("backend", [
    "memory", pytest.param("postgres", marks=pytest.mark.skipif(
        not os.getenv("CROWDMIND_TEST_DATABASE_URL"), reason="requires disposable PostgreSQL",
    )),
])
def test_export_is_owner_only_and_public_report_omits_founder_quotes(auth_client, monkeypatch, backend):  # noqa: F811
    client, keys = auth_client
    owner_id, other_id = uuid4(), uuid4()
    if backend == "postgres":
        dsn = os.environ["CROWDMIND_TEST_DATABASE_URL"]
        monkeypatch.setenv("DATABASE_URL", dsn)
        monkeypatch.delitem(main.app.dependency_overrides, get_store)
        migrate()
        with psycopg.connect(dsn) as conn:
            conn.execute("INSERT INTO auth.users (id) VALUES (%s), (%s)", (owner_id, other_id))
    owner = keys.bearer_headers(owner_id)
    other = keys.bearer_headers(other_id)
    monkeypatch.setenv("REPORT_SHARE_SECRET", "test-signing-key-for-private-vs-shared-exports")
    monkeypatch.setattr(rate_limit.UpstashRateLimiter, "check_share", lambda *_a, **_kw: None)

    def finish_with_founder_quote(idea, chat, on_node, **kwargs):
        on_node("research", 0)
        return product_fixture()

    monkeypatch.setattr(execution, "run_simulation", finish_with_founder_quote)
    request = {"idea": IDEA, "evidence": {"filename": "research.csv", "text_column": 0,
                                         "content": f"comment\n{FOUNDER_QUOTE}\n"}}
    created = client.post("/simulate/with-evidence", json=request, headers=owner)
    assert created.status_code == 202
    run_id = created.json()["runId"]
    assert wait_for_run(client, run_id, owner)["status"] == "succeeded"
    share = client.post(f"/runs/{run_id}/share", headers=owner).json()["token"]
    shared = client.post("/shared/report", json={"token": share})
    assert shared.status_code == 200 and FOUNDER_QUOTE not in shared.text

    for format, signature in (("pdf", b"%PDF-"), ("csv", b"\xef\xbb\xbfpersona_id,")):
        path = f"/runs/{run_id}/export/{format}"
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"Authorization": f"Bearer {share}"}).status_code == 401
        assert client.get(path, headers=other).status_code == 404
        downloaded = client.get(path, headers=owner)
        assert downloaded.status_code == 200 and downloaded.content.startswith(signature)
        assert downloaded.headers["Cache-Control"] == "private, no-store"
        assert downloaded.headers["Content-Disposition"] == f'attachment; filename="crowd-mind-{run_id}.{format}"'
        text = downloaded.text if format == "csv" else "\n".join(
            page.extract_text() for page in PdfReader(BytesIO(downloaded.content)).pages
        )
        assert FOUNDER_QUOTE in text
    assert client.delete(f"/v1/runs/{run_id}", headers=owner).status_code == 204
    assert client.get(f"/runs/{run_id}/export/pdf", headers=owner).status_code == 404


def test_learner_exports_show_comprehension_and_one_row_per_learner(auth_client):  # noqa: F811
    client, keys = auth_client
    owner = keys.bearer_headers(uuid4())
    created = client.post("/simulate/learners", headers=owner, json={
        "article": "Evaporation removes heat from a surface. That transfer cools the surface.", "level": "beginner",
    })
    assert created.status_code == 202
    run_id = created.json()["runId"]
    assert wait_for_run(client, run_id, owner)["status"] == "succeeded"
    csv_response = client.get(f"/runs/{run_id}/export/csv", headers=owner)
    rows = list(csv.DictReader(StringIO(csv_response.content.decode("utf-8-sig"), newline="")))
    assert len(rows) == 5 and all(row["level"] and row["final_vote"] for row in rows)
    pdf = client.get(f"/runs/{run_id}/export/pdf", headers=owner)
    text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
    assert "Comprehension" in text and "Suggested rewrite" in text
