from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from counselbot.security import AccessContext

DB = Path("data/veridian_legal_dataset/veridian_legal.db")


class Generator:
    def __init__(self, sql: str):
        self.sql = sql
        self.requests = []

    def generate_sql(self, request):
        self.requests.append(request)
        return self.sql


class Formatter:
    def __init__(self):
        self.requests = []

    def format_answer(self, request):
        self.requests.append(request)
        return f"{request.columns}: {request.rows} ({request.units})"


def service(context, sql):
    from counselbot.sql_rag import SecureSQLRAGService

    generator, formatter = Generator(sql), Formatter()
    return SecureSQLRAGService(DB, context, generator, formatter), generator, formatter


def test_count_is_scoped_differently_for_two_counsel():
    sql = "SELECT COUNT(*) AS total FROM scoped_contracts_register"
    rao, _, rf = service(AccessContext(username="adv.rao", role="corporate_counsel", matters=frozenset({"MTR-017"})), sql)
    nair, _, nf = service(AccessContext(username="adv.nair", role="corporate_counsel", matters=frozenset({"MTR-031"})), sql)
    rao.answer("How many contracts?")
    nair.answer("How many contracts?")
    assert rf.requests[0].rows != nf.requests[0].rows


def test_empty_matters_exposes_only_none_rows():
    sql = "SELECT COUNT(*) AS total FROM scoped_contracts_register"
    svc, _, fmt = service(AccessContext(username="empty", role="corporate_counsel", matters=frozenset()), sql)
    svc.answer("Count contracts")
    expected = sqlite3.connect(f"file:{DB}?mode=ro&immutable=1", uri=True).execute(
        "SELECT COUNT(*) FROM contracts_register WHERE matter_id = ?", ("NONE",)
    ).fetchone()
    assert fmt.requests[0].rows == (expected,)


def test_gc_wildcard_can_sum_and_group_both_tables():
    sql = """SELECT status, ROUND(SUM(claim_amount_inr_lakh), 2) AS total
             FROM scoped_litigation_cases GROUP BY status ORDER BY status"""
    svc, gen, fmt = service(AccessContext(username="gc", role="general_counsel", matters=frozenset({"*"})), sql)
    answer = svc.answer("Total claims by status")
    assert len(fmt.requests[0].rows) > 1
    assert "₹ lakh" in answer
    assert {table.name for table in gen.requests[0].tables} == {"scoped_contracts_register", "scoped_litigation_cases"}


def test_date_and_list_query_are_supported():
    sql = "SELECT contract_id, expiry_date FROM scoped_contracts_register WHERE expiry_date >= '2027-01-01' ORDER BY expiry_date LIMIT 5"
    svc, _, fmt = service(AccessContext(username="rao", role="corporate_counsel", matters=frozenset({"MTR-017"})), sql)
    svc.answer("List five contracts expiring after 2027")
    assert 0 < len(fmt.requests[0].rows) <= 5


def test_corporate_counsel_cannot_query_litigation():
    svc, _, _ = service(AccessContext(username="rao", role="corporate_counsel", matters=frozenset({"MTR-017"})), "SELECT COUNT(*) FROM scoped_litigation_cases")
    with pytest.raises(PermissionError, match="not permitted"):
        svc.answer("Count litigation")


@pytest.mark.parametrize("role", ["litigation_counsel", "compliance_officer", "paralegal"])
def test_other_roles_rejected_before_generation(role):
    svc, gen, _ = service(AccessContext(username="x", role=role, matters=frozenset()), "SELECT 1")
    with pytest.raises(PermissionError):
        svc.answer("Count")
    assert not gen.requests


@pytest.mark.parametrize("sql", [
    "UPDATE scoped_contracts_register SET status='x'",
    "DELETE FROM scoped_contracts_register",
    "DROP TABLE scoped_contracts_register",
    "PRAGMA table_info(scoped_contracts_register)",
    "ATTACH DATABASE '/tmp/x' AS x",
    "SELECT * FROM contracts_register",
    "SELECT * FROM sqlite_master",
    "SELECT 1; SELECT 2",
    "SELECT COUNT(*) FROM scoped_contracts_register UNION SELECT 1",
    "WITH RECURSIVE x(v) AS (SELECT 1 UNION ALL SELECT v+1 FROM x) SELECT * FROM x",
    "SELECT load_extension('x')",
    "SELECT randomblob(1000000000)",
    "SELECT * FROM scoped_contracts_register a CROSS JOIN scoped_contracts_register b",
    "SELECT COUNT(*) FROM scoped_contracts_register -- ; DROP TABLE x",
])
def test_unsafe_generated_sql_is_rejected(sql):
    svc, _, fmt = service(AccessContext(username="gc", role="general_counsel", matters=frozenset({"*"})), sql)
    with pytest.raises(ValueError, match="unsafe SQL"):
        svc.answer("question")
    assert not fmt.requests


@pytest.mark.parametrize("sql", ["```sql\nSELECT COUNT(*) FROM scoped_contracts_register\n```", "Here is SQL: SELECT 1"])
def test_provider_wrappers_are_handled_conservatively(sql):
    svc, _, fmt = service(AccessContext(username="rao", role="corporate_counsel", matters=frozenset()), sql)
    if sql.startswith("```"):
        svc.answer("count")
        assert fmt.requests
    else:
        with pytest.raises(ValueError, match="unsafe SQL"):
            svc.answer("count")


def test_result_limits_fail_closed():
    svc, _, _ = service(AccessContext(username="gc", role="general_counsel", matters=frozenset({"*"})), "SELECT * FROM scoped_contracts_register")
    svc.max_rows = 2
    with pytest.raises(RuntimeError, match="limit"):
        svc.answer("list everything")


def test_column_and_vm_step_limits_fail_closed():
    context = AccessContext(username="gc", role="general_counsel", matters=frozenset({"*"}))
    svc, _, _ = service(context, "SELECT contract_id, counterparty FROM scoped_contracts_register LIMIT 1")
    svc.max_columns = 1
    with pytest.raises(RuntimeError, match="column limit"):
        svc.answer("two columns")
    svc, _, _ = service(context, "SELECT SUM(contract_value_inr_lakh) FROM scoped_contracts_register")
    svc.max_vm_steps = 0
    with pytest.raises(RuntimeError, match="rejected"):
        svc.answer("sum")


def test_formatter_receives_only_scoped_result_and_units():
    svc, gen, fmt = service(AccessContext(username="rao", role="corporate_counsel", matters=frozenset({"MTR-017"})), "SELECT SUM(contract_value_inr_lakh) AS value FROM scoped_contracts_register")
    svc.answer("total value")
    request = fmt.requests[0]
    assert request.units == "Currency values are ₹ lakh; 1 crore = 100 lakh."
    assert not hasattr(request, "connection") and not hasattr(request, "context")
    assert gen.requests[0].allowed_columns


def test_plain_signature_uses_server_bound_immutable_context():
    from inspect import signature
    from counselbot.sql_rag import bind_sql_rag_service, sql_rag_chain

    ctx = AccessContext(username="rao", role="corporate_counsel", matters=frozenset({"MTR-017"}))
    svc, _, _ = service(ctx, "SELECT COUNT(*) FROM scoped_contracts_register")
    assert str(signature(sql_rag_chain)) == "(question: 'str', allowed_matters: 'list[str]') -> 'str'"
    with bind_sql_rag_service(svc):
        assert sql_rag_chain("count", ["MTR-017"])
        with pytest.raises(PermissionError):
            sql_rag_chain("count", ["MTR-031"])


def test_source_db_hash_and_counts_never_change():
    before = hashlib.sha256(DB.read_bytes()).hexdigest()
    conn = sqlite3.connect(f"file:{DB}?mode=ro&immutable=1", uri=True)
    counts = tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("contracts_register", "litigation_cases"))
    conn.close()
    svc, _, _ = service(AccessContext(username="gc", role="general_counsel", matters=frozenset({"*"})), "SELECT COUNT(*) FROM scoped_contracts_register")
    svc.answer("count")
    assert hashlib.sha256(DB.read_bytes()).hexdigest() == before
    conn = sqlite3.connect(f"file:{DB}?mode=ro&immutable=1", uri=True)
    assert tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("contracts_register", "litigation_cases")) == counts


@pytest.mark.parametrize("sql", [
    "SELECT contract_id FROM scoped_contracts_register WHERE contract_id IN (" + ",".join(repr(str(i)) for i in range(300)) + ")",
    "SELECT " + ",".join(f"contract_id AS c{i}" for i in range(200)) + " FROM scoped_contracts_register",
    "SELECT contract_id FROM scoped_contracts_register WHERE " + " OR ".join("status='Active'" for _ in range(300)),
    "SELECT " + ",".join(f"contract_id AS p{i}" for i in range(2000)) + " FROM scoped_contracts_register",
    "SELECT contract_id FROM scoped_contracts_register WHERE " + " OR ".join("status='Active'" for _ in range(1000)),
    "SELECT contract_id FROM scoped_contracts_register WHERE " + "(" * 80 + "status='Active'" + ")" * 80,
    "SELECT status FROM scoped_contracts_register GROUP BY " + ",".join("status" for _ in range(40)),
    "SELECT contract_id FROM scoped_contracts_register ORDER BY " + ",".join("contract_id" for _ in range(40)),
    "SELECT contract_id AS " + "x" * 300 + " FROM scoped_contracts_register",
    "SELECT contract_id FROM scoped_contracts_register WHERE status='" + "x" * 3000 + "'",
])
def test_generated_sql_complexity_limits_reject_adversarial_ast(sql):
    svc, _, fmt = service(AccessContext(username="gc", role="general_counsel", matters=frozenset({"*"})), sql)
    with pytest.raises(ValueError, match="unsafe SQL"):
        svc.answer("question")
    assert not fmt.requests


def test_generated_sql_length_is_rejected_before_parser(monkeypatch):
    from counselbot import sql_rag

    called = False
    def parse_must_not_run(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError
    monkeypatch.setattr(sql_rag, "parse", parse_must_not_run)
    with pytest.raises(ValueError, match="unsafe SQL"):
        sql_rag._validate_sql("SELECT '" + "x" * 25_000 + "'", frozenset({"scoped_contracts_register"}))
    assert called is False


def test_nested_select_projection_limit_cannot_be_bypassed():
    projections = ",".join("contract_id" for _ in range(33))
    sql = f"SELECT contract_id FROM (SELECT {projections} FROM scoped_contracts_register)"
    svc, _, fmt = service(AccessContext(username="gc", role="general_counsel", matters=frozenset({"*"})), sql)
    with pytest.raises(ValueError, match="projection count"):
        svc.answer("question")
    assert not fmt.requests


@pytest.mark.parametrize("clause", ["GROUP BY", "ORDER BY"])
def test_nested_select_group_and_order_limits_cannot_be_bypassed(clause):
    items = ",".join("contract_id" for _ in range(33))
    sql = f"SELECT contract_id FROM (SELECT contract_id FROM scoped_contracts_register {clause} {items})"
    svc, _, fmt = service(AccessContext(username="gc", role="general_counsel", matters=frozenset({"*"})), sql)
    with pytest.raises(ValueError, match="grouping or ordering"):
        svc.answer("question")
    assert not fmt.requests


def test_nested_select_predicate_limit_cannot_be_bypassed():
    predicates = " OR ".join("status='Active'" for _ in range(101))
    sql = f"SELECT contract_id FROM (SELECT contract_id FROM scoped_contracts_register WHERE {predicates})"
    svc, _, fmt = service(AccessContext(username="gc", role="general_counsel", matters=frozenset({"*"})), sql)
    with pytest.raises(ValueError, match="unsafe SQL"):
        svc.answer("question")
    assert not fmt.requests


@pytest.mark.parametrize("sql", [
    "SELECT '(' || ')' || '(((((((((((((((((((((((((((((((((((((((((' AS status FROM scoped_contracts_register LIMIT 1",
    'SELECT contract_id AS "identifier(((((((((((((((((((((((((((((((((((((((()" FROM scoped_contracts_register LIMIT 1',
    "SELECT 'it''s ((((((((((((((((((((((((((((((((((((((((((' AS status FROM scoped_contracts_register LIMIT 1",
    'SELECT contract_id AS "quoted""((((((((((((((((((((((((((((((((((((((" FROM scoped_contracts_register LIMIT 1',
    f"SELECT contract_id AS `identifier{'(' * 41}` FROM scoped_contracts_register LIMIT 1",
    f"SELECT contract_id AS [identifier{'(' * 41}] FROM scoped_contracts_register LIMIT 1",
])
def test_parenthesis_scan_ignores_sqlite_quoted_text_and_identifiers(sql):
    svc, _, fmt = service(AccessContext(username="gc", role="general_counsel", matters=frozenset({"*"})), sql)
    svc.answer("quoted parentheses")
    assert fmt.requests


@pytest.mark.parametrize("sql", [
    "SELECT 'unterminated FROM scoped_contracts_register",
    'SELECT contract_id AS "unterminated FROM scoped_contracts_register',
    "SELECT contract_id AS `unterminated FROM scoped_contracts_register",
    "SELECT contract_id AS [unterminated FROM scoped_contracts_register",
])
def test_unmatched_sql_quotes_fail_during_normal_parse(sql):
    svc, _, fmt = service(AccessContext(username="gc", role="general_counsel", matters=frozenset({"*"})), sql)
    with pytest.raises(ValueError, match="parse failure"):
        svc.answer("bad quote")
    assert not fmt.requests


@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) AS total FROM scoped_contracts_register",
    "SELECT ROUND(SUM(contract_value_inr_lakh), 2) AS total FROM scoped_contracts_register",
    "SELECT status, COUNT(*) AS total FROM scoped_contracts_register GROUP BY status ORDER BY status",
    "SELECT contract_id, expiry_date FROM scoped_contracts_register WHERE status = 'Active' ORDER BY expiry_date LIMIT 5",
])
def test_four_normal_analytical_query_shapes_remain_supported(sql):
    svc, _, fmt = service(AccessContext(username="gc", role="general_counsel", matters=frozenset({"*"})), sql)
    svc.answer("normal analysis")
    assert fmt.requests


def test_explicit_trusted_target_scope_excludes_none_rows():
    context = AccessContext(username="rao", role="corporate_counsel", matters=frozenset({"MTR-017"}))
    svc, _, fmt = service(context, "SELECT COUNT(*) AS total FROM scoped_contracts_register")
    svc.answer("Count Falcon contracts", target_matters=frozenset({"MTR-017"}))
    expected = sqlite3.connect(f"file:{DB}?mode=ro&immutable=1", uri=True).execute(
        "SELECT COUNT(*) FROM contracts_register WHERE matter_id = ?", ("MTR-017",)
    ).fetchone()
    assert fmt.requests[0].rows == (expected,)


def test_target_scope_must_be_subset_of_server_context_and_gc_wildcard_allows_known_target():
    svc, gen, _ = service(
        AccessContext(username="rao", role="corporate_counsel", matters=frozenset({"MTR-017"})),
        "SELECT COUNT(*) FROM scoped_contracts_register",
    )
    with pytest.raises(PermissionError):
        svc.answer("Count Meridian", target_matters=frozenset({"MTR-031"}))
    assert not gen.requests
    gc, _, fmt = service(
        AccessContext(username="gc", role="general_counsel", matters=frozenset({"*"})),
        "SELECT COUNT(*) FROM scoped_contracts_register",
    )
    gc.answer("Count NovaGen", target_matters=frozenset({"MTR-044"}))
    assert fmt.requests
