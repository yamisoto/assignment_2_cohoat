#!/usr/bin/env python3
"""Offline, evaluation-only comparison on the existing synthetic Qdrant generation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from importlib.metadata import version
from pathlib import Path
from typing import Any

from counselbot.evaluation import (
    EVALUATION_CASES, EvaluationCase, _expected_rank, _ranked_summary, write_private_report,
)
from counselbot.retrieval import (
    DENSE_MODEL, RERANK_MODEL, SPARSE_MODEL, HybridRetriever, _canonical_chunk_payload,
    build_access_filter, open_retriever, SearchResult,
)
from counselbot.security import AccessContext, is_authorized


def _case(case_id: str, question: str, role: str, matters: set[str], document: str, section: str) -> EvaluationCase:
    return EvaluationCase(
        case_id=case_id, question=question,
        context=AccessContext(username=f"evaluation.{case_id}", role=role, matters=frozenset(matters)),
        expected_source_document=document, expected_section_title=section,
    )


# Exact identifiers and one paraphrase, all taken from the wording of the assignment brief.
IDENTIFIER_CASES = (
    _case("clause-12-1", "What does Clause 12.1 say?", "corporate_counsel", {"MTR-017"},
          "Vendor_MSA_Template.pdf", "12. Limitation of Liability"),
    _case("trademark-tm-4851122", "trademark TM-4851122", "corporate_counsel", {"MTR-017"},
          "Trademark_and_Brand_Protection_Guide.pdf", "1. Veridian's Registered Marks"),
    _case("patent-in-512345", "patent IN 512345", "corporate_counsel", {"MTR-017"},
          "Patent_and_Invention_Disclosure_Process.pdf", "4. Key Patents in the Portfolio"),
    _case("section-12a-mediation", "Section 12A mediation", "litigation_counsel", {"MTR-031"},
          "Court_Filing_and_Limitation_Guide.pdf", "2. Commercial Disputes"),
    _case("vendor-data-leak-paraphrase", "how quickly must a vendor tell us about a data leak?",
          "corporate_counsel", {"MTR-017"}, "Vendor_MSA_Template.pdf", "8. Data Protection"),
)
ALL_CASES = EVALUATION_CASES + IDENTIFIER_CASES


def dense_search(retriever: Any, query: str, context: Any, *, limit: int = 10) -> tuple[SearchResult, ...]:
    """Dense branch with the exact production filter and post-query authorization check."""
    vector = list(next(iter(retriever.dense_model.query_embed(query))))
    response = retriever.client.query_points(
        collection_name=retriever.collection_name,
        query=vector, using="dense", query_filter=build_access_filter(context),
        limit=limit, with_payload=True,
    )
    results = []
    for point in response.points:
        try:
            payload = _canonical_chunk_payload(point.payload)
        except ValueError:
            continue
        if is_authorized(context, {
            "collection": payload["collection"], "access_roles": payload["access_roles"],
            "matter_id": payload["matter_id"],
        }):
            results.append(SearchResult(id=point.id, score=point.score, payload=payload))
    return tuple(results)


def hybrid_search(retriever: Any, query: str, context: Any, *, limit: int = 10) -> tuple[SearchResult, ...]:
    """Fused dense + BM25 order with no reranking.

    A retriever that owns a reranker always reranks, so this uses the same client and
    embedding models without one.
    """
    fused = HybridRetriever(retriever.client, retriever.collection_name,
                            retriever.dense_model, retriever.sparse_model)
    return fused.search(query, context, limit=limit, prefetch_limit=10)


def verify_index_source(client: Any, collection_name: str, source: Path) -> int:
    """Compare every indexed payload to the immutable evaluation input, not just counts."""
    expected = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines() if line]
    actual = []
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=collection_name, offset=offset, limit=128, with_payload=True,
            with_vectors=False,
        )
        actual.extend(point.payload for point in points)
        if offset is None:
            break
    def by_id(rows):
        canonical = {}
        for row in rows:
            item = dict(row)
            if "access_roles" in item:
                item["access_roles"] = sorted(item["access_roles"])
            canonical[item["chunk_id"]] = item
        return canonical
    if len(actual) != len(expected) or by_id(actual) != by_id(expected):
        raise ValueError("index payloads differ from synthetic chunk source")
    return len(actual)


def compare_cases(retriever: Any, cases: Any = ALL_CASES, *,
                  dense_search_fn=dense_search, hybrid_search_fn=hybrid_search) -> list[dict[str, Any]]:
    rows = []
    for case in cases:
        runs = {
            "dense_only": dense_search_fn(retriever, case.question, case.context, limit=10),
            "hybrid_rrf": hybrid_search_fn(retriever, case.question, case.context, limit=10),
            "hybrid_rerank": retriever.search(case.question, case.context, candidate_limit=10, top_n=3),
        }
        modes = {}
        for name, result in runs.items():
            order = [_ranked_summary(point) for point in result]
            rank = _expected_rank(order, case)
            modes[name] = {
                "citations": [{"rank": i, **citation} for i, citation in enumerate(order, 1)],
                "expected_rank": rank,
                "top_three_hit": rank is not None and rank <= 3,
            }
        rows.append({
            "case_id": case.case_id, "question": case.question,
            "context": {"role": case.context.role, "matters": sorted(case.context.matters)},
            "expected": {"source_document": case.expected_source_document,
                         "section_title": case.expected_section_title},
            "modes": modes,
        })
    return rows


def render_markdown(report: dict[str, Any]) -> str:
    metadata = report["metadata"]
    lines = ["# Offline synthetic retrieval comparison", "",
             "Evaluation-only; no answer generation or production authorization interface.", "",
             f"Source SHA-256: `{metadata['source_sha256']}`", "",
             "| Query | Mode | Expected rank | Top-3 hit | Ranked citations (chunk ID — document — section) |",
             "|---|---|---:|:---:|---|"]
    for row in report["queries"]:
        for mode, outcome in row["modes"].items():
            citations = "<br>".join(
                f"{item['rank']}. `{item['chunk_id']}` — {item['source_document']} — {item['section_title']}"
                for item in outcome["citations"]
            ) or "(none)"
            lines.append(f"| {row['case_id']} | {mode} | {outcome['expected_rank'] if outcome['expected_rank'] is not None else 'not in returned set'} | {'yes' if outcome['top_three_hit'] else 'no'} | {citations} |")
    lines.extend(["", "## Computation and reproduction", "",
                  "Expected rank matches both the specified document and section within the returned set; absent means not in the returned set, not absent from the whole index. Each mode receives the same fixed question and trusted role/matter context. Dense and both hybrid branches use the same production Qdrant authorization filter; dense and hybrid also recheck each returned payload. Reranking uses the production ten-candidate path and returns three.", ""])
    for key, value in metadata.items():
        lines.append(f"- {key}: `{json.dumps(value, sort_keys=True)}`")
    lines.extend(["", "## Limits", "", "Only ten fixed synthetic questions and one local indexed generation; top-three hit is a retrieval metric, not answer correctness or a claim about real legal material. Dense/RRF report up to ten results while rerank reports up to three; missing expected rank is censored at each mode's returned limit. Model and Qdrant version/platform differences may alter tie ordering or scores.", ""])
    return "\n".join(lines)


def _write_private_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=Path("indexes/counselbot_qdrant"))
    parser.add_argument("--source", type=Path, default=Path("artifacts/chunks.jsonl"))
    parser.add_argument("--output-dir", type=Path, default=Path("artifacts/final-qa"))
    args = parser.parse_args()
    retriever = open_retriever(args.index, local_files_only=True)
    try:
        count = verify_index_source(retriever.client, retriever.collection_name, args.source)
        rows = compare_cases(retriever)
        model_dir = getattr(getattr(retriever.reranker, "model", None), "_model_dir", None)
        metadata = {
            "source_path": args.source.as_posix(),
            "source_sha256": hashlib.sha256(args.source.read_bytes()).hexdigest(),
            "index_path": args.index.as_posix(),
            "index_generation": (args.index / "CURRENT").read_text(encoding="ascii"),
            "index_payloads_verified_equal_to_source": count,
            "index_point_count": retriever.client.count(retriever.collection_name, exact=True).count,
            "collection": retriever.collection_name,
            "models": {"dense": DENSE_MODEL, "sparse": SPARSE_MODEL, "rerank": RERANK_MODEL},
            "rerank_model_snapshot": Path(model_dir).name if model_dir is not None else "unknown",
            "versions": {"fastembed": version("fastembed"), "qdrant-client": version("qdrant-client")},
            "limits": {"dense_returned": 10, "hybrid_prefetch_per_branch": 10,
                       "hybrid_returned": 10, "rerank_candidates": 10, "rerank_returned": 3},
            "filter": "build_access_filter(context) on dense and both RRF prefetch branches; post-query canonical authorization recheck",
            "metric": "exact source_document AND section_title; 1-based rank in returned set; top_three_hit iff rank <= 3",
            "command": "HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 FASTEMBED_CACHE_PATH=$PWD/.model-cache .venv/bin/python scripts/evaluate_three_modes.py",
        }
        report = {"metadata": metadata, "query_count": len(rows), "mode_count": 3,
                  "queries": rows,
                  "top_three_hits": {name: sum(row["modes"][name]["top_three_hit"] for row in rows)
                                     for name in ("dense_only", "hybrid_rrf", "hybrid_rerank")}}
        output = args.output_dir
        write_private_report(output / "three-mode-retrieval.json", report)
        _write_private_text(output / "three-mode-retrieval.md", render_markdown(report))
    finally:
        retriever.client.close()
    print(json.dumps({"queries": len(rows), "modes": 3, "top_three_hits": report["top_three_hits"],
                      "json": str((output / "three-mode-retrieval.json").resolve()),
                      "markdown": str((output / "three-mode-retrieval.md").resolve())}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
