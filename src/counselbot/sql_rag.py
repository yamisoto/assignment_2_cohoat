"""Secure, provider-neutral SQL RAG over per-request scoped copies."""

from __future__ import annotations

import re
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field
from sqlglot import exp, parse

from .security import AccessContext

UNITS = "Currency values are ₹ lakh; 1 crore = 100 lakh."
MATTERS = frozenset({"MTR-017", "MTR-023", "MTR-031", "MTR-044"})
CONTRACT_COLUMNS = (
    "contract_id", "counterparty", "contract_type", "business_unit",
    "contract_value_inr_lakh", "status", "start_date", "expiry_date",
    "risk_tier", "governing_law", "owner", "auto_renew",
)
LITIGATION_COLUMNS = (
    "case_id", "forum", "case_type", "counterparty", "our_role",
    "claim_amount_inr_lakh", "status", "filing_date", "next_hearing_date",
    "outside_counsel", "exposure_category",
)
TABLE_COLUMNS = {
    "scoped_contracts_register": CONTRACT_COLUMNS,
    "scoped_litigation_cases": LITIGATION_COLUMNS,
}
SOURCE_SCHEMAS = {
    "contracts_register": CONTRACT_COLUMNS + ("matter_id",),
    "litigation_cases": LITIGATION_COLUMNS + ("matter_id",),
}
ALLOWED_FUNCTIONS = frozenset({"COUNT", "SUM", "AVG", "MIN", "MAX", "ROUND", "COALESCE", "DATE", "STRFTIME", "LOWER", "UPPER", "LENGTH", "ABS"})
MAX_SQL_CHARS = 16_384
MAX_SQL_BYTES = 24_576
MAX_AST_NODES = 500
MAX_AST_DEPTH = 40
MAX_IN_ITEMS = 100
MAX_PROJECTIONS = 32
MAX_ALIASES = 32
MAX_GROUP_ORDER_ITEMS = 32
MAX_PREDICATES = 100
MAX_IDENTIFIER_CHARS = 128
MAX_LITERAL_CHARS = 1_024


class TableDescription(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    name: str
    columns: tuple[str, ...]


class SQLGenerationRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    question: str = Field(min_length=1)
    tables: tuple[TableDescription, ...]
    allowed_columns: tuple[str, ...]
    rules: str


class SQLFormatRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    question: str
    columns: tuple[str, ...]
    rows: tuple[tuple[object, ...], ...]
    units: str = UNITS


class SQLGenerationProvider(Protocol):
    def generate_sql(self, request: SQLGenerationRequest) -> str: ...


class SQLAnswerFormatter(Protocol):
    def format_answer(self, request: SQLFormatRequest) -> str: ...


def _strip_fence(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("unsafe SQL: provider returned malformed output")
    text = value.strip()
    match = re.fullmatch(r"```(?:sql)?\s*\n(.*?)\n```", text, re.IGNORECASE | re.DOTALL)
    if match:
        text = match.group(1).strip()
    if "--" in text or "/*" in text or "*/" in text:
        raise ValueError("unsafe SQL: comments are forbidden")
    return text


def _validate_sql(raw: object, permitted_tables: frozenset[str]) -> str:
    text = _strip_fence(raw)
    try:
        byte_length = len(text.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise ValueError("unsafe SQL: generated query is malformed") from exc
    if len(text) > MAX_SQL_CHARS or byte_length > MAX_SQL_BYTES:
        raise ValueError("unsafe SQL: generated query is too long")
    # Avoid handing pathological parenthesis nesting to the parser itself.
    nesting = 0
    quote: str | None = None
    index = 0
    while index < len(text):
        character = text[index]
        if quote is not None:
            if character == quote:
                if index + 1 < len(text) and text[index + 1] == quote:
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if character in {"'", '"', "`"}:
            quote = character
            index += 1
            continue
        if character == "[":
            quote = "]"
            index += 1
            continue
        if character == "(":
            nesting += 1
            if nesting > MAX_AST_DEPTH:
                raise ValueError("unsafe SQL: expression nesting is excessive")
        elif character == ")":
            nesting = max(0, nesting - 1)
        index += 1
    try:
        statements = [item for item in parse(text, read="sqlite") if item is not None]
    except Exception as exc:
        raise ValueError("unsafe SQL: parse failure") from exc
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise ValueError("unsafe SQL: exactly one SELECT is required")
    tree = statements[0]
    node_count = 0
    stack: list[tuple[exp.Expression, int]] = [(tree, 1)]
    while stack:
        node, depth = stack.pop()
        node_count += 1
        if node_count > MAX_AST_NODES or depth > MAX_AST_DEPTH:
            raise ValueError("unsafe SQL: expression complexity is excessive")
        if isinstance(node, exp.In) and len(node.expressions) > MAX_IN_ITEMS:
            raise ValueError("unsafe SQL: IN list is excessive")
        if isinstance(node, exp.Identifier) and len(node.name) > MAX_IDENTIFIER_CHARS:
            raise ValueError("unsafe SQL: identifier is too long")
        if isinstance(node, exp.Literal) and len(str(node.this)) > MAX_LITERAL_CHARS:
            raise ValueError("unsafe SQL: literal is too long")
        for value in node.args.values():
            if isinstance(value, exp.Expression):
                stack.append((value, depth + 1))
            elif isinstance(value, list):
                stack.extend((child, depth + 1) for child in value if isinstance(child, exp.Expression))
    for select in tree.find_all(exp.Select):
        if len(select.expressions) > MAX_PROJECTIONS:
            raise ValueError("unsafe SQL: projection count is excessive")
        if sum(isinstance(expression, exp.Alias) for expression in select.expressions) > MAX_ALIASES:
            raise ValueError("unsafe SQL: alias count is excessive")
        for clause_name in ("group", "order"):
            clause = select.args.get(clause_name)
            if clause is not None and len(clause.expressions) > MAX_GROUP_ORDER_ITEMS:
                raise ValueError("unsafe SQL: grouping or ordering is excessive")

        predicate_count = 0
        scoped_nodes = [select]
        while scoped_nodes:
            node = scoped_nodes.pop()
            if node is not select and isinstance(node, exp.Select):
                continue
            if isinstance(node, (exp.Predicate, exp.And, exp.Or)):
                predicate_count += 1
                if predicate_count > MAX_PREDICATES:
                    raise ValueError("unsafe SQL: predicate complexity is excessive")
            for value in node.args.values():
                if isinstance(value, exp.Expression):
                    scoped_nodes.append(value)
                elif isinstance(value, list):
                    scoped_nodes.extend(child for child in value if isinstance(child, exp.Expression))
    if tree.args.get("with_") is not None or tree.find(exp.Union) is not None:
        raise ValueError("unsafe SQL: CTEs and set operations are forbidden")
    if list(tree.find_all(exp.Join)):
        raise ValueError("unsafe SQL: joins are forbidden")
    tables = {node.name.lower() for node in tree.find_all(exp.Table)}
    if tables and tables <= set(TABLE_COLUMNS) and not tables <= permitted_tables:
        raise PermissionError("SQL relation is not permitted for this role")
    if not tables or not tables <= permitted_tables:
        raise ValueError("unsafe SQL: relation is not permitted")
    allowed_columns = {c.lower() for table in tables for c in TABLE_COLUMNS[table]}
    allowed_columns.update(alias.alias.lower() for alias in tree.find_all(exp.Alias) if alias.alias)
    for column in tree.find_all(exp.Column):
        if column.name != "*" and column.name.lower() not in allowed_columns:
            raise ValueError("unsafe SQL: column is not permitted")
    for function in tree.find_all(exp.Func):
        name = function.sql_name().upper()
        if name not in ALLOWED_FUNCTIONS:
            raise ValueError("unsafe SQL: function is not permitted")
    if len(list(tree.find_all(exp.Subquery))) > 1:
        raise ValueError("unsafe SQL: excessive subqueries")
    return tree.sql(dialect="sqlite")


def _validated_source(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise RuntimeError("SQL source is unavailable")
    source = sqlite3.connect(f"file:{path.resolve()}?mode=ro&immutable=1", uri=True)
    source.execute("PRAGMA query_only=ON")
    actual_tables = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if actual_tables != set(SOURCE_SCHEMAS):
        source.close()
        raise RuntimeError("SQL source schema mismatch")
    for table, expected in SOURCE_SCHEMAS.items():
        actual = tuple(row[1] for row in source.execute(f'PRAGMA table_info("{table}")'))
        if actual != expected:
            source.close()
            raise RuntimeError("SQL source schema mismatch")
    return source


def _create_scoped_database(path: Path, context: AccessContext, target_matters: frozenset[str] | None = None) -> tuple[sqlite3.Connection, frozenset[str]]:
    if "*" in context.matters and context.role != "general_counsel":
        raise PermissionError("wildcard matter access is not permitted")
    if context.role not in {"corporate_counsel", "general_counsel"}:
        raise PermissionError("SQL analytics are not permitted for this role")
    permitted = {"scoped_contracts_register"}
    if context.role == "general_counsel":
        permitted.add("scoped_litigation_cases")
    if target_matters is not None:
        if not isinstance(target_matters, frozenset) or not target_matters or not target_matters <= MATTERS:
            raise PermissionError("invalid target matter scope")
        if context.matters != frozenset({"*"}) and not target_matters <= context.matters:
            raise PermissionError("target matter scope is not permitted")
        matters: tuple[str, ...] | None = tuple(sorted(target_matters))
    else:
        matters = None if context.matters == frozenset({"*"}) else ("NONE", *sorted(context.matters))
    if matters is not None and any(item != "NONE" and item not in MATTERS for item in matters):
        raise PermissionError("invalid matter scope")

    source = _validated_source(path)
    scoped = sqlite3.connect(":memory:")
    try:
        for scoped_name in sorted(permitted):
            source_name = scoped_name.removeprefix("scoped_")
            columns = TABLE_COLUMNS[scoped_name]
            definitions = []
            info = source.execute(f'PRAGMA table_info("{source_name}")').fetchall()
            type_by_name = {row[1]: row[2] for row in info}
            for column in columns:
                definitions.append(f'"{column}" {type_by_name[column]}')
            scoped.execute(f'CREATE TABLE "{scoped_name}" ({", ".join(definitions)})')
            selected = ", ".join(f'"{c}"' for c in columns)
            query = f'SELECT {selected} FROM "{source_name}"'
            params: tuple[str, ...] = ()
            if matters is not None:
                query += f" WHERE matter_id IN ({','.join('?' for _ in matters)})"
                params = tuple(matters)
            rows = source.execute(query, params).fetchall()
            placeholders = ",".join("?" for _ in columns)
            scoped.executemany(f'INSERT INTO "{scoped_name}" VALUES ({placeholders})', rows)
        scoped.commit()
    finally:
        source.close()
    scoped.execute("PRAGMA query_only=ON")
    return scoped, frozenset(permitted)


def _install_authorizer(connection: sqlite3.Connection, tables: frozenset[str]) -> None:
    allowed_actions = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}

    def authorize(action, arg1, _arg2, _db, _trigger):
        if action not in allowed_actions:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ and (arg1 or "").lower() not in tables:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    connection.set_authorizer(authorize)


class SQLServiceFactory:
    """Create a fresh context-bound service for each authenticated request."""

    def __init__(self, database_path: Path, generator: SQLGenerationProvider, formatter: SQLAnswerFormatter):
        self.database_path = Path(database_path)
        self.generator = generator
        self.formatter = formatter

    def for_context(self, context: AccessContext) -> "SecureSQLRAGService":
        return SecureSQLRAGService(self.database_path, context, self.generator, self.formatter)

    def is_ready(self) -> bool:
        try:
            source = _validated_source(self.database_path)
        except Exception:
            return False
        source.close()
        for component, method in ((self.generator, "generate_sql"), (self.formatter, "format_answer")):
            if not callable(getattr(component, method, None)):
                return False
            probe = getattr(component, "is_ready", None)
            if callable(probe):
                try:
                    if probe() is not True:
                        return False
                except Exception:
                    return False
        return True


class SecureSQLRAGService:
    """A service bound to one immutable server-resolved access context."""

    def __init__(self, database_path: Path, context: AccessContext, generator: SQLGenerationProvider, formatter: SQLAnswerFormatter, *, max_rows: int = 50, max_columns: int = 12, timeout_seconds: float = 0.25, max_vm_steps: int = 100_000):
        self.database_path = Path(database_path)
        self.context = AccessContext.model_validate(context, strict=True)
        self.generator = generator
        self.formatter = formatter
        self.max_rows = max_rows
        self.max_columns = max_columns
        self.timeout_seconds = timeout_seconds
        self.max_vm_steps = max_vm_steps

    @property
    def allowed_matters(self) -> list[str]:
        return ["*"] if self.context.matters == frozenset({"*"}) else sorted(self.context.matters)

    def answer(self, question: str, *, target_matters: frozenset[str] | None = None) -> str:
        if not isinstance(question, str) or not question.strip():
            raise ValueError("question is required")
        scoped, tables = _create_scoped_database(self.database_path, self.context, target_matters)
        try:
            request = SQLGenerationRequest(
                question=question,
                tables=tuple(TableDescription(name=t, columns=TABLE_COLUMNS[t]) for t in sorted(tables)),
                allowed_columns=tuple(sorted({c for t in tables for c in TABLE_COLUMNS[t]})),
                rules="Return one SQLite SELECT only. Use only supplied scoped tables and columns. No comments, CTEs, set operations, joins, or unlisted functions.",
            )
            sql = _validate_sql(self.generator.generate_sql(request), tables)
            _install_authorizer(scoped, tables)
            deadline = time.monotonic() + self.timeout_seconds
            progress_interval = max(1, min(1_000, self.max_vm_steps))
            completed_steps = 0

            def interrupt_expensive_query() -> int:
                nonlocal completed_steps
                completed_steps += progress_interval
                return int(completed_steps > self.max_vm_steps or time.monotonic() > deadline)

            scoped.set_progress_handler(interrupt_expensive_query, progress_interval)
            try:
                cursor = scoped.execute(sql)
                if cursor.description is None or len(cursor.description) > self.max_columns:
                    raise RuntimeError("SQL result column limit exceeded")
                rows = cursor.fetchmany(self.max_rows + 1)
            except sqlite3.Error as exc:
                raise RuntimeError("SQL execution was rejected") from exc
            if len(rows) > self.max_rows:
                raise RuntimeError("SQL result row limit exceeded")
            result = SQLFormatRequest(
                question=question,
                columns=tuple(item[0] for item in cursor.description),
                rows=tuple(tuple(value for value in row) for row in rows),
            )
            answer = self.formatter.format_answer(result)
            if not isinstance(answer, str) or not answer.strip():
                raise RuntimeError("formatter returned invalid output")
            return answer
        finally:
            scoped.close()


_BOUND_SERVICE: ContextVar[SecureSQLRAGService | None] = ContextVar("counselbot_sql_rag_service", default=None)


@contextmanager
def bind_sql_rag_service(service: SecureSQLRAGService):
    token = _BOUND_SERVICE.set(service)
    try:
        yield
    finally:
        _BOUND_SERVICE.reset(token)


def sql_rag_chain(question: str, allowed_matters: list[str]) -> str:
    """Assignment-compatible seam; role remains server-bound and uncallable by clients."""
    service = _BOUND_SERVICE.get()
    if service is None:
        raise RuntimeError("SQL RAG service is not configured")
    if allowed_matters != service.allowed_matters:
        raise PermissionError("matter scope does not match server context")
    return service.answer(question)
