"""Evaluation-only fixed Phase 4 reranking benchmark."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .security import AccessContext


class EvaluationCase(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    case_id: str = Field(min_length=1)
    question: str = Field(min_length=1)
    context: AccessContext
    expected_source_document: str = Field(min_length=1)
    expected_section_title: str = Field(min_length=1)


EVALUATION_CASES = (
    EvaluationCase(
        case_id="falcon-due-diligence",
        question="What key due diligence risks were found for Project Falcon?",
        context=AccessContext(
            username="evaluation.corporate",
            role="corporate_counsel",
            matters=frozenset({"MTR-017"}),
        ),
        expected_source_document="Project_Falcon_Due_Diligence_Memo.pdf",
        expected_section_title="2. Key Due Diligence Findings",
    ),
    EvaluationCase(
        case_id="meridian-settlement-authority",
        question="What is the approved walk-away settlement authority in the Meridian arbitration?",
        context=AccessContext(
            username="evaluation.litigation",
            role="litigation_counsel",
            matters=frozenset({"MTR-031"}),
        ),
        expected_source_document="Meridian_Arbitration_Strategy_Memo.pdf",
        expected_section_title="4. Settlement Strategy",
    ),
    EvaluationCase(
        case_id="harbor-substantiated-findings",
        question="Which findings have been substantiated in the Project Harbor investigation?",
        context=AccessContext(
            username="evaluation.compliance",
            role="compliance_officer",
            matters=frozenset({"MTR-023"}),
        ),
        expected_source_document="Project_Harbor_Investigation_Interim_Report.pdf",
        expected_section_title="2. Findings to Date",
    ),
    EvaluationCase(
        case_id="contract-retention",
        question="How long must executed contracts be retained after expiry or termination?",
        context=AccessContext(
            username="evaluation.paralegal",
            role="paralegal",
            matters=frozenset(),
        ),
        expected_source_document="Document_Retention_Policy.pdf",
        expected_section_title="2. Retention Schedule",
    ),
    EvaluationCase(
        case_id="vendor-msa-termination",
        question="What termination rights and cure period apply under the vendor MSA?",
        context=AccessContext(
            username="evaluation.corporate",
            role="corporate_counsel",
            matters=frozenset(),
        ),
        expected_source_document="Vendor_MSA_Template.pdf",
        expected_section_title="6. Termination",
    ),
)


def _ranked_summary(item: Any) -> dict[str, str]:
    if hasattr(item, "payload"):
        source = item.payload
    else:
        source = item
    return {
        "source_document": source["source_document"] if isinstance(source, dict) else source.source_document,
        "section_title": source["section_title"] if isinstance(source, dict) else source.section_title,
        "collection": source["collection"] if isinstance(source, dict) else source.collection,
        "chunk_id": source["chunk_id"] if isinstance(source, dict) else source.chunk_id,
    }


def _expected_rank(order: list[dict[str, str]], case: EvaluationCase) -> int | None:
    for index, item in enumerate(order, start=1):
        if (
            item["source_document"] == case.expected_source_document
            and item["section_title"] == case.expected_section_title
        ):
            return index
    return None


def evaluate_cases(
    raw_retriever: Any,
    reranked_retriever: Any,
    cases: tuple[EvaluationCase, ...] = EVALUATION_CASES,
) -> list[dict[str, Any]]:
    outcomes: list[dict[str, Any]] = []
    for case in cases:
        raw = raw_retriever.search(case.question, case.context, limit=10, prefetch_limit=10)
        reranked = reranked_retriever.search(
            case.question,
            case.context,
            candidate_limit=10,
            top_n=3,
        )
        raw_order = [_ranked_summary(item) for item in raw]
        reranked_order = [_ranked_summary(item) for item in reranked]
        reranked_rank = _expected_rank(reranked_order, case)
        outcomes.append(
            {
                "case_id": case.case_id,
                "question": case.question,
                "expected": {
                    "source_document": case.expected_source_document,
                    "section_title": case.expected_section_title,
                },
                "rrf_order": raw_order,
                "reranked_order": reranked_order,
                "expected_rank_rrf": _expected_rank(raw_order, case),
                "expected_rank_reranked": reranked_rank,
                "order_changed": raw_order[: len(reranked_order)] != reranked_order,
                "expected_in_reranked_top_3": reranked_rank is not None,
            }
        )
    return outcomes


def write_private_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        encoded = (json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8")
        view = memoryview(encoded)
        while view:
            written = os.write(descriptor, view)
            if written <= 0:
                raise OSError("failed to write evaluation report")
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    path.chmod(0o600)
