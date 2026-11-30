from __future__ import annotations

from pathlib import Path
import sqlite3

import pytest
from fastapi.testclient import TestClient

from counselbot.answers import AnswerService, GenerationEvidence, GenerationRequest
from counselbot.api import AppSettings, UserStore, create_app
from counselbot.local_demo import (
    LocalAnalyticalFormatter,
    LocalAnalyticalGenerator,
    LocalExtractiveProvider,
    create_local_demo_app,
)
from counselbot.security import AccessContext
from counselbot.sql_rag import SQLFormatRequest, SQLGenerationRequest, TableDescription
from counselbot.sql_rag import SQLServiceFactory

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
    assert app.state.local_demo_retriever.closed


def test_composition_uses_only_embedded_local_components(monkeypatch):
    monkeypatch.setenv("COUNSELBOT_MODE", "local-demo")
    monkeypatch.setenv("COUNSELBOT_TOKEN_SECRET", SECRET)
    opened = {}

    class Retriever:
        closed = False
        def is_ready(self):
            return True
        def close(self):
            self.closed = True
        def search(self, *args, **kwargs):
            return ()

    def fake_open(path, *, local_files_only=False):
        opened["path"] = path
        opened["local_files_only"] = local_files_only
        return Retriever()

    monkeypatch.setattr("counselbot.local_demo.open_retriever", fake_open)
    app = create_local_demo_app(ROOT)
    assert opened["path"] == ROOT / "indexes/counselbot_qdrant"
    assert opened["local_files_only"] is True
    assert __import__("os").environ["HF_HUB_OFFLINE"] == "1"
    assert __import__("os").environ["TRANSFORMERS_OFFLINE"] == "1"
    assert type(app.state.local_demo_answer_service.provider).__name__ == "LocalExtractiveProvider"
    assert type(app.state.local_demo_sql_factory.generator).__name__ == "LocalAnalyticalGenerator"
    assert app.state.local_demo_mode == "local-extractive"
    assert not any(name.startswith(("openai", "anthropic", "boto")) for name in vars(app.state))


@pytest.mark.parametrize("kind", ["missing", "wrong_schema"])
def test_sql_factory_readiness_rejects_unusable_database(tmp_path, kind):
    database = tmp_path / "bad.db"
    if kind == "wrong_schema":
        connection = sqlite3.connect(database)
        connection.execute("CREATE TABLE wrong (id INTEGER)")
        connection.close()
    factory = SQLServiceFactory(database, LocalAnalyticalGenerator(), LocalAnalyticalFormatter())
    assert factory.is_ready() is False


def test_sql_factory_readiness_rejects_unreadable_database(monkeypatch):
    factory = SQLServiceFactory(
        ROOT / "data/veridian_legal_dataset/veridian_legal.db",
        LocalAnalyticalGenerator(), LocalAnalyticalFormatter(),
    )
    monkeypatch.setattr(
        "counselbot.sql_rag.sqlite3.connect",
        lambda *args, **kwargs: (_ for _ in ()).throw(sqlite3.OperationalError("unreadable")),
    )
    assert factory.is_ready() is False


@pytest.mark.parametrize(("retriever_ready", "provider_ready"), [(False, True), (True, False)])
def test_health_rejects_closed_retriever_or_unavailable_provider(retriever_ready, provider_ready):
    class Retriever:
        def is_ready(self):
            return retriever_ready

    class Provider(LocalExtractiveProvider):
        def is_ready(self):
            return provider_ready

    sql = SQLServiceFactory(
        ROOT / "data/veridian_legal_dataset/veridian_legal.db",
        LocalAnalyticalGenerator(), LocalAnalyticalFormatter(),
    )
    app = create_app(
        settings=AppSettings(local_demo=True, token_secret=SECRET),
        user_store=UserStore.from_seed(ROOT / "data/veridian_legal_dataset/users_seed.json"),
        answer_service=AnswerService(Retriever(), Provider()), sql_service_factory=sql,
    )
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["document_rag"] is False


def test_composition_failure_closes_partially_allocated_retriever_once(monkeypatch):
    monkeypatch.setenv("COUNSELBOT_MODE", "local-demo")
    monkeypatch.setenv("COUNSELBOT_TOKEN_SECRET", SECRET)
    calls = []

    class Retriever:
        def is_ready(self):
            return True

        def close(self):
            calls.append("close")

    monkeypatch.setattr("counselbot.local_demo.open_retriever", lambda *a, **k: Retriever())
    monkeypatch.setattr("counselbot.local_demo.UserStore.from_seed", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("seed failed")))
    with pytest.raises(RuntimeError, match="seed failed"):
        create_local_demo_app(ROOT)
    assert calls == ["close"]


def test_composition_cleanup_failure_preserves_primary_error(monkeypatch):
    monkeypatch.setenv("COUNSELBOT_MODE", "local-demo")
    monkeypatch.setenv("COUNSELBOT_TOKEN_SECRET", SECRET)
    close_calls = 0

    class Retriever:
        def is_ready(self):
            return True

        def close(self):
            nonlocal close_calls
            close_calls += 1
            raise RuntimeError("close failed")

    monkeypatch.setattr("counselbot.local_demo.open_retriever", lambda *a, **k: Retriever())
    monkeypatch.setattr(
        "counselbot.local_demo.UserStore.from_seed",
        lambda *a, **k: (_ for _ in ()).throw(LookupError("seed failed")),
    )
    with pytest.raises(ExceptionGroup) as caught:
        create_local_demo_app(ROOT)

    assert close_calls == 1
    assert [str(error) for error in caught.value.exceptions] == [
        "seed failed", "close failed"
    ]


def test_direct_python_composition_is_network_denied_and_missing_cache_is_clear(monkeypatch, tmp_path):
    monkeypatch.setenv("COUNSELBOT_MODE", "local-demo")
    monkeypatch.setenv("COUNSELBOT_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("FASTEMBED_CACHE_PATH", str(tmp_path / "empty-cache"))
    attempts = []

    def denied(*args, **kwargs):
        attempts.append((args, kwargs))
        raise AssertionError("network attempted")

    monkeypatch.setattr("socket.create_connection", denied)
    monkeypatch.setattr("requests.sessions.Session.request", denied)
    with pytest.raises(RuntimeError, match="cached local inference models are unavailable"):
        create_local_demo_app(ROOT)
    assert attempts == []


def test_launcher_targets_demo_runtime_on_exact_loopback(monkeypatch):
    from counselbot.launcher import launch

    called = {}
    monkeypatch.setattr("counselbot.launcher.uvicorn.run", lambda *args, **kwargs: called.update({"args": args, **kwargs}))
    launch("127.0.0.1", 8000)
    assert called["args"] == ("counselbot.demo_runtime:app",)
    assert called["host"] == "127.0.0.1"
    assert called["access_log"] is False
