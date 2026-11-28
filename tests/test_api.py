from __future__ import annotations

import base64
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from counselbot.api import AppSettings, UserStore, create_app
from counselbot.answers import AnswerResponse, SourceCitation

SECRET = "s" * 32
SEED = Path("data/veridian_legal_dataset/users_seed.json")


class Documents:
    def answer(self, question, context):
        if "missing" in question:
            return AnswerResponse(answer="No accessible results were found for your question.", sources=(), role=context.role, access_status="no_accessible_results")
        return AnswerResponse(answer="Grounded [E1]", sources=(SourceCitation(source_document="x.pdf", section_title="s", collection="contracts"),), role=context.role, access_status="authorized")


class SQL:
    def for_context(self, context):
        class Bound:
            def answer(self, question):
                return f"SQL answer for {context.username}"
        return Bound()


def settings(**changes):
    values = dict(local_demo=True, token_secret=SECRET, issuer="counselbot-local", audience="counselbot-api", token_ttl_seconds=300, max_login_attempts=3, lockout_seconds=60)
    values.update(changes)
    return AppSettings(**values)


def client(*, documents=True, sql=True, store=None, config=None):
    app = create_app(settings=config or settings(), user_store=store or UserStore.from_seed(SEED), answer_service=Documents() if documents else None, sql_service_factory=SQL() if sql else None)
    return TestClient(app)


def login(c, username="adv.rao", password="demo@123"):
    response = c.post("/login", json={"username": username, "password": password})
    assert response.status_code == 200
    return response.json()["access_token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_all_endpoints_and_security_headers():
    with client() as c:
        token = login(c)
        assert c.get("/me", headers=auth(token)).json()["role"] == "corporate_counsel"
        assert c.get("/collections/corporate_counsel", headers=auth(token)).status_code == 200
        chat = c.post("/chat", headers=auth(token), json={"question": "What does the Falcon contract say?"})
        assert chat.status_code == 200
        assert chat.json() == {"answer": "Grounded [E1]", "sources": [{"source_document": "x.pdf", "section_title": "s", "collection": "contracts"}], "retrieval_type": "hybrid_rag", "role": "corporate_counsel", "access_status": "ok"}
        health = c.get("/health")
        assert health.json() == {"status": "ready", "document_rag": True, "sql_rag": True}
        assert health.headers["x-content-type-options"] == "nosniff"
        assert "access-control-allow-origin" not in health.headers


def test_wrong_password_is_generic_and_lockout_applies():
    with client() as c:
        for _ in range(3):
            response = c.post("/login", json={"username": "adv.rao", "password": "wrong"})
            assert response.status_code == 401 and response.json()["detail"] == "Invalid credentials"
        assert c.post("/login", json={"username": "adv.rao", "password": "demo@123"}).status_code == 401
        unknown = c.post("/login", json={"username": "does-not-exist", "password": "wrong"})
        assert unknown.status_code == 401 and unknown.json()["detail"] == "Invalid credentials"


def test_chat_forbids_client_identity_fields():
    with client() as c:
        token = login(c)
        for field, value in [("role", "general_counsel"), ("matters", ["*"]), ("username", "gc.sharma")]:
            response = c.post("/chat", headers=auth(token), json={"question": "hello", field: value})
            assert response.status_code == 422


def test_router_sql_role_restrictions_and_neutral_empty():
    with client() as c:
        rao = login(c)
        sql = c.post("/chat", headers=auth(rao), json={"question": "How many contracts are active?"}).json()
        assert sql["retrieval_type"] == "sql_rag" and sql["sources"] == [] and sql["access_status"] == "ok"
        blocked = c.post("/chat", headers=auth(rao), json={"question": "How many litigation cases are open?"}).json()
        assert blocked["access_status"] == "role_restricted" and blocked["sources"] == []
        empty = c.post("/chat", headers=auth(rao), json={"question": "missing document"}).json()
        assert empty["access_status"] == "no_accessible_results"
        assert "exist" not in empty["answer"].lower()
        para = login(c, "para.sneha")
        restricted = c.post("/chat", headers=auth(para), json={"question": "Count contracts"}).json()
        assert restricted["access_status"] == "role_restricted"


def test_same_role_users_are_resolved_separately_server_side():
    with client() as c:
        rao, nair = login(c, "adv.rao"), login(c, "adv.nair")
        assert c.post("/chat", headers=auth(rao), json={"question": "Count contracts"}).json()["answer"] == "SQL answer for adv.rao"
        assert c.post("/chat", headers=auth(nair), json={"question": "Count contracts"}).json()["answer"] == "SQL answer for adv.nair"
        assert c.get("/me", headers=auth(rao)).json()["matters"] == ["MTR-017"]
        assert c.get("/me", headers=auth(nair)).json()["matters"] == ["MTR-031"]


def test_collections_does_not_enable_role_enumeration():
    with client() as c:
        token = login(c)
        assert c.get("/collections/general_counsel", headers=auth(token)).status_code == 404
        assert c.get("/collections/not-a-role", headers=auth(token)).status_code == 404


def _decode(token):
    h, p, s = token.split(".")
    decode = lambda value: json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))
    return decode(h), decode(p), s


def _forge(payload, secret=SECRET, header=None):
    from counselbot.api import encode_token
    return encode_token(payload, secret.encode(), header=header)


@pytest.mark.parametrize("mutation", ["flip", "alg_none", "wrong_key", "expired", "future", "issuer", "audience", "role", "matter", "wildcard", "jti"])
def test_token_attacks_are_rejected(mutation):
    with client() as c:
        token = login(c)
        header, payload, _ = _decode(token)
        if mutation == "flip":
            token = token[:-1] + ("A" if token[-1] != "A" else "B")
        elif mutation == "alg_none":
            token = _forge(payload, header={"alg": "none", "typ": "JWT"})
        elif mutation == "wrong_key":
            token = _forge(payload, "x" * 32)
        elif mutation == "expired":
            payload["exp"] = int(time.time()) - 1; token = _forge(payload)
        elif mutation == "future":
            payload["nbf"] = int(time.time()) + 60; token = _forge(payload)
        elif mutation == "issuer":
            payload["iss"] = "wrong"; token = _forge(payload)
        elif mutation == "audience":
            payload["aud"] = "wrong"; token = _forge(payload)
        elif mutation == "role":
            payload["role"] = "general_counsel"; token = _forge(payload)
        elif mutation == "matter":
            payload["matters"] = ["MTR-031"]; token = _forge(payload)
        elif mutation == "wildcard":
            payload["matters"] = ["*"]; token = _forge(payload)
        elif mutation == "jti":
            payload["jti"] = "different-signed-jti"; token = _forge(payload)
        response = c.get("/me", headers=auth(token))
        assert response.status_code == 401 and response.json()["detail"] == "Invalid credentials"


def test_deleted_user_and_auth_version_change_revoke_token():
    store = UserStore.from_seed(SEED)
    with client(store=store) as c:
        token = login(c)
        store.delete("adv.rao")
        assert c.get("/me", headers=auth(token)).status_code == 401
    store = UserStore.from_seed(SEED)
    with client(store=store) as c:
        token = login(c)
        store.bump_auth_version("adv.rao")
        assert c.get("/me", headers=auth(token)).status_code == 401


def test_demo_users_fail_closed_outside_local_demo_and_secret_is_required():
    app = create_app(settings=settings(local_demo=False), user_store=UserStore.from_seed(SEED))
    with pytest.raises(RuntimeError, match="LOCAL DEMO"):
        with TestClient(app):
            pass
    with pytest.raises(ValueError):
        AppSettings(local_demo=True, token_secret="short")


def test_unconfigured_health_is_not_ready_and_reveals_no_paths_or_names():
    with client(documents=False, sql=False) as c:
        response = c.get("/health")
        assert response.status_code == 503
        body = response.text
        assert body == '{"status":"not_ready","document_rag":false,"sql_rag":false}'
        assert "MTR-" not in body and "/opt/" not in body and SECRET not in body


def test_loopback_launcher_rejects_non_loopback_hosts(monkeypatch):
    from counselbot.launcher import launch
    called = {}
    monkeypatch.setattr("counselbot.launcher.uvicorn.run", lambda *a, **kw: called.update(kw))
    launch("127.0.0.1", 8000)
    assert called["host"] == "127.0.0.1"
    for host in ["0.0.0.0", "::", "localhost", "192.168.1.2"]:
        with pytest.raises(ValueError, match="127.0.0.1"):
            launch(host, 8000)


def test_request_size_limit_and_generic_missing_auth():
    with client() as c:
        assert c.get("/me").status_code == 401
        response = c.post("/login", content=b"x" * 70_000, headers={"content-type": "application/json", "content-length": "70000"})
        assert response.status_code == 413
        assert response.headers["x-content-type-options"] == "nosniff"
