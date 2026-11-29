from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from counselbot.answers import GenerationEvidence, GenerationRequest
from counselbot.api import AppSettings
from counselbot.local_demo import (
    LocalAnalyticalFormatter,
    LocalAnalyticalGenerator,
    LocalExtractiveProvider,
    create_local_demo_app,
)
from counselbot.security import AccessContext
from counselbot.sql_rag import SQLFormatRequest, SQLGenerationRequest, TableDescription

ROOT = Path(__file__).resolve().parents[1]
SECRET = "phase-eight-local-demo-secret-32-bytes"


def generation_request(text: str = "The agreement requires thirty days' written notice. More detail follows.") -> GenerationRequest:
    evidence = (
        GenerationEvidence(
            citation_id="E1",
            text=text,
            source_document="agreement.pdf",
            section_title="Termination",
            collection="contracts",
        ),
    )
    return GenerationRequest(question="What notice is required?", instruction="grounded", evidence=evidence, prompt="closed")


def sql_request(question: str, *, litigation: bool = False) -> SQLGenerationRequest:
    table = "scoped_litigation_cases" if litigation else "scoped_contracts_register"
    columns = ("case_id", "status", "claim_amount_inr_lakh") if litigation else (
        "contract_id", "status", "business_unit", "contract_value_inr_lakh"
    )
    return SQLGenerationRequest(
        question=question,
        tables=(TableDescription(name=table, columns=columns),),
        allowed_columns=columns,
        rules="one select",
    )


def test_local_extractive_provider_returns_only_top_evidence_with_exact_citation():
    generated = LocalExtractiveProvider().generate(generation_request())
    assert generated.answer == "Local extractive demo: The agreement requires thirty days' written notice. [E1]"
    assert generated.citations == ("E1",)


def test_local_analytical_generator_has_narrow_allowlisted_grammar():
    generator = LocalAnalyticalGenerator()
    assert generator.generate_sql(sql_request("How many contracts are active?")) == (
        "SELECT COUNT(*) AS count FROM scoped_contracts_register WHERE status = 'Active'"
    )
    assert generator.generate_sql(sql_request("Count contracts by status.")) == (
        "SELECT status, COUNT(*) AS count FROM scoped_contracts_register GROUP BY status ORDER BY status"
    )
    assert generator.generate_sql(sql_request("What is the total contract value?")) == (
        "SELECT ROUND(SUM(contract_value_inr_lakh), 2) AS total_value_inr_lakh FROM scoped_contracts_register"
    )
    assert generator.generate_sql(sql_request("Count open litigation cases by status", litigation=True)) == (
        "SELECT status, COUNT(*) AS count FROM scoped_litigation_cases WHERE status = 'Open' GROUP BY status ORDER BY status"
    )
    with pytest.raises(ValueError, match="unsupported local demo analytical question"):
        generator.generate_sql(sql_request("Show every contract and counterparty"))
    with pytest.raises(ValueError, match="unsupported local demo analytical question"):
        generator.generate_sql(sql_request("Count contracts by injected_column"))


def test_local_analytical_formatter_is_deterministic_and_discloses_units():
    formatter = LocalAnalyticalFormatter()
    assert formatter.format_answer(SQLFormatRequest(question="count", columns=("count",), rows=((62,),))) == "Count: 62."
    grouped = formatter.format_answer(
        SQLFormatRequest(question="count by status", columns=("status", "count"), rows=(("Active", 4), ("Expired", 2)))
    )
    assert grouped == "Active: 4; Expired: 2."
    money = formatter.format_answer(
        SQLFormatRequest(question="total", columns=("total_value_inr_lakh",), rows=((123.5,),))
    )
    assert money == "Total value: ₹123.5 lakh."


def test_local_demo_composition_requires_explicit_mode_and_secret(monkeypatch):
    monkeypatch.delenv("COUNSELBOT_MODE", raising=False)
    monkeypatch.delenv("COUNSELBOT_TOKEN_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="explicit local-demo mode"):
        create_local_demo_app(ROOT)
    monkeypatch.setenv("COUNSELBOT_MODE", "local-demo")
    monkeypatch.setenv("COUNSELBOT_TOKEN_SECRET", "short")
    with pytest.raises(ValueError, match="at least 32 bytes"):
        create_local_demo_app(ROOT)


def test_real_embedded_index_answer_source_sql_count_and_neutral_wall(monkeypatch):
    monkeypatch.setenv("COUNSELBOT_MODE", "local-demo")
    monkeypatch.setenv("COUNSELBOT_TOKEN_SECRET", SECRET)
    app = create_local_demo_app(ROOT)
    with TestClient(app) as client:
        assert client.get("/health").json() == {
            "status": "ready", "document_rag": True, "sql_rag": True
        }
        token = client.post("/login", json={"username": "adv.rao", "password": "demo@123"}).json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        document = client.post("/chat", headers=headers, json={"question": "What does Project Falcon due diligence say about data privacy?"})
        assert document.status_code == 200
        payload = document.json()
        assert payload["retrieval_type"] == "hybrid_rag"
        assert payload["answer"].startswith("Local extractive demo:") and "[E1]" in payload["answer"]
        assert payload["sources"] and payload["sources"][0]["source_document"]

        count = client.post("/chat", headers=headers, json={"question": "How many contracts are there?"})
        assert count.status_code == 200
        assert count.json()["answer"] == "Count: 62."

        restricted = client.post("/chat", headers=headers, json={"question": "How many litigation cases are open?"})
        fabricated = client.post("/chat", headers=headers, json={"question": "How many contracts concern MTR-999?"})
        forbidden = client.post("/chat", headers=headers, json={"question": "How many contracts concern MTR-031?"})
        assert restricted.json()["access_status"] == "role_restricted"
        assert fabricated.json() == forbidden.json()
    app.state.local_demo_retriever.client.close()


def test_composition_uses_only_embedded_local_components(monkeypatch):
    monkeypatch.setenv("COUNSELBOT_MODE", "local-demo")
    monkeypatch.setenv("COUNSELBOT_TOKEN_SECRET", SECRET)
    opened = {}

    class Retriever:
        client = type("Client", (), {"close": lambda self: None})()
        def search(self, *args, **kwargs):
            return ()

    def fake_open(path):
        opened["path"] = path
        return Retriever()

    monkeypatch.setattr("counselbot.local_demo.open_retriever", fake_open)
    app = create_local_demo_app(ROOT)
    assert opened["path"] == ROOT / "indexes/counselbot_qdrant"
    assert type(app.state.local_demo_answer_service.provider).__name__ == "LocalExtractiveProvider"
    assert type(app.state.local_demo_sql_factory.generator).__name__ == "LocalAnalyticalGenerator"
    assert app.state.local_demo_mode == "local-extractive"
    assert not any(name.startswith(("openai", "anthropic", "boto")) for name in vars(app.state))


def test_launcher_targets_demo_runtime_on_exact_loopback(monkeypatch):
    from counselbot.launcher import launch

    called = {}
    monkeypatch.setattr("counselbot.launcher.uvicorn.run", lambda *args, **kwargs: called.update({"args": args, **kwargs}))
    launch("127.0.0.1", 8000)
    assert called["args"] == ("counselbot.demo_runtime:app",)
    assert called["host"] == "127.0.0.1"
    assert called["access_log"] is False
