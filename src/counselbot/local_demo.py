"""Explicit, deterministic, network-free composition for the local assignment demo."""

from __future__ import annotations

import re
import os
from pathlib import Path

from .answers import AnswerService, GeneratedAnswer, GenerationRequest
from .api import AppSettings, UserStore, _resource_close_failures, create_app
from .retrieval import ModelCacheUnavailable, open_retriever
from .sql_rag import SQLFormatRequest, SQLGenerationRequest, SQLServiceFactory

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_SPACE = re.compile(r"\s+")
_LITIGATION_WORDS = re.compile(r"\b(?:litigation|cases?|claims?|hearings?|forums?)\b", re.IGNORECASE)
_COUNT_WORDS = re.compile(r"\b(?:how\s+many|count|number\s+of)\b", re.IGNORECASE)
_SUM_WORDS = re.compile(r"\b(?:sum|total)\b", re.IGNORECASE)
_AVERAGE_WORDS = re.compile(r"\b(?:average|avg|mean)\b", re.IGNORECASE)


class LocalExtractiveProvider:
    """Return a short excerpt from the highest-ranked authorized evidence only."""

    def __init__(self, *, max_chars: int = 320):
        self.max_chars = max_chars

    def is_ready(self) -> bool:
        return True

    def generate(self, request: GenerationRequest) -> GeneratedAnswer:
        if not request.evidence:
            raise ValueError("local extractive demo requires evidence")
        evidence = request.evidence[0]
        normalized = _SPACE.sub(" ", evidence.text).strip()
        first_sentence = _SENTENCE_END.split(normalized, maxsplit=1)[0]
        excerpt = first_sentence[: self.max_chars].rstrip()
        if len(first_sentence) > self.max_chars:
            excerpt = excerpt.rsplit(" ", 1)[0].rstrip(" ,;:") + "…"
        return GeneratedAnswer(
            answer=f"Local extractive demo: {excerpt} [{evidence.citation_id}]",
            citations=(evidence.citation_id,),
        )


_GROUP_COLUMNS = {
    "status": ("status", re.compile(r"\b(?:by|group(?:ed)?\s+by|breakdown\s+by)\s+status\b", re.IGNORECASE)),
    "business_unit": ("business unit", re.compile(r"\b(?:by|group(?:ed)?\s+by|breakdown\s+by)\s+business\s+unit\b", re.IGNORECASE)),
    "owner": ("owner", re.compile(r"\b(?:by|group(?:ed)?\s+by|breakdown\s+by)\s+owner\b", re.IGNORECASE)),
    "risk_tier": ("risk tier", re.compile(r"\b(?:by|group(?:ed)?\s+by|breakdown\s+by)\s+risk\s+tier\b", re.IGNORECASE)),
    "forum": ("forum", re.compile(r"\b(?:by|group(?:ed)?\s+by|breakdown\s+by)\s+forum\b", re.IGNORECASE)),
    "case_type": ("case type", re.compile(r"\b(?:by|group(?:ed)?\s+by|breakdown\s+by)\s+case\s+type\b", re.IGNORECASE)),
    "exposure_category": ("exposure category", re.compile(r"\b(?:by|group(?:ed)?\s+by|breakdown\s+by)\s+exposure\s+category\b", re.IGNORECASE)),
}


class LocalAnalyticalGenerator:
    """Compile a small intent grammar into fixed allowlisted SQLite templates."""

    def generate_sql(self, request: SQLGenerationRequest) -> str:
        question = request.question.strip()
        available = {table.name: set(table.columns) for table in request.tables}
        wants_litigation = bool(_LITIGATION_WORDS.search(question))
        table = "scoped_litigation_cases" if wants_litigation else "scoped_contracts_register"
        if table not in available:
            raise PermissionError("requested analytical relation is not permitted")

        group = next(
            (column for column, (_label, pattern) in _GROUP_COLUMNS.items() if pattern.search(question)),
            None,
        )
        if group is None and re.search(r"\b(?:by|group(?:ed)?\s+by|breakdown\s+by)\b", question, re.IGNORECASE):
            raise ValueError("unsupported local demo analytical question")
        if group is not None and group not in available[table]:
            raise ValueError("unsupported local demo analytical question")

        fixed_predicate = ""
        lowered = question.lower()
        if re.search(r"\bactive\b", lowered):
            fixed_predicate = " WHERE status = 'Active'"
        elif re.search(r"\bopen\b", lowered):
            fixed_predicate = " WHERE status = 'Open'"

        if _COUNT_WORDS.search(question) or group is not None:
            if group is None:
                return f"SELECT COUNT(*) AS count FROM {table}{fixed_predicate}"
            return (
                f"SELECT {group}, COUNT(*) AS count FROM {table}{fixed_predicate} "
                f"GROUP BY {group} ORDER BY {group}"
            )

        numeric = "claim_amount_inr_lakh" if wants_litigation else "contract_value_inr_lakh"
        if numeric not in available[table]:
            raise ValueError("unsupported local demo analytical question")
        if _AVERAGE_WORDS.search(question):
            aggregate = f"ROUND(AVG({numeric}), 2) AS average_value_inr_lakh"
        elif _SUM_WORDS.search(question) and re.search(r"\b(?:value|amount|exposure)\b", question, re.IGNORECASE):
            aggregate = f"ROUND(SUM({numeric}), 2) AS total_value_inr_lakh"
        else:
            raise ValueError("unsupported local demo analytical question")
        if group is None:
            return f"SELECT {aggregate} FROM {table}{fixed_predicate}"
        return (
            f"SELECT {group}, {aggregate} FROM {table}{fixed_predicate} "
            f"GROUP BY {group} ORDER BY {group}"
        )


class LocalAnalyticalFormatter:
    """Format bounded scoped rows without generation or external calls."""

    _LABELS = {
        "count": "Count",
        "total_value_inr_lakh": "Total value",
        "average_value_inr_lakh": "Average value",
    }

    def format_answer(self, request: SQLFormatRequest) -> str:
        if not request.rows:
            return "No matching analytical rows were found."
        columns = request.columns
        if len(columns) == 1 and len(request.rows) == 1:
            label = self._LABELS.get(columns[0], columns[0].replace("_", " ").title())
            value = request.rows[0][0]
            suffix = " lakh" if columns[0].endswith("_inr_lakh") else ""
            currency = "₹" if suffix else ""
            return f"{label}: {currency}{value}{suffix}."
        rendered = []
        for row in request.rows:
            if len(row) != len(columns):
                raise RuntimeError("analytical row shape mismatch")
            key = str(row[0])
            values = []
            for column, value in zip(columns[1:], row[1:], strict=True):
                currency = "₹" if column.endswith("_inr_lakh") else ""
                suffix = " lakh" if currency else ""
                values.append(f"{currency}{value}{suffix}")
            rendered.append(f"{key}: {', '.join(values)}")
        return "; ".join(rendered) + "."


def create_local_demo_app(project_root: Path | None = None):
    """Compose accepted core services only when explicit local-demo auth is enabled."""

    settings = AppSettings.from_env()
    if not settings.local_demo:
        raise RuntimeError("explicit local-demo mode is required")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    root = Path(project_root or Path(__file__).resolve().parents[2]).resolve()
    retriever = None
    try:
        try:
            retriever = open_retriever(
                root / "indexes/counselbot_qdrant", local_files_only=True
            )
        except ModelCacheUnavailable as exc:
            raise RuntimeError(
                "cached local inference models are unavailable; acquire dense, sparse, "
                "and reranker models separately before offline demo startup"
            ) from exc
        answer_service = AnswerService(retriever, LocalExtractiveProvider())
        sql_factory = SQLServiceFactory(
            root / "data/veridian_legal_dataset/veridian_legal.db",
            LocalAnalyticalGenerator(),
            LocalAnalyticalFormatter(),
        )
        if not answer_service.is_ready() or not sql_factory.is_ready():
            raise RuntimeError("local demo services failed startup readiness validation")
        app = create_app(
            settings=settings,
            user_store=UserStore.from_seed(root / "data/veridian_legal_dataset/users_seed.json"),
            answer_service=answer_service,
            sql_service_factory=sql_factory,
            owned_resources=(retriever,),
        )
    except BaseException as app_error:
        resources = (retriever,) if retriever is not None else ()
        close_failures = _resource_close_failures(resources)
        if close_failures:
            raise BaseExceptionGroup(
                "local composition and owned-resource cleanup failures",
                [app_error, *close_failures],
            ) from None
        raise
    app.state.local_demo_mode = "local-extractive"
    app.state.local_demo_retriever = retriever
    app.state.local_demo_answer_service = answer_service
    app.state.local_demo_sql_factory = sql_factory
    return app
