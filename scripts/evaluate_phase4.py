#!/usr/bin/env python3
"""Evaluation-only Phase 4 reranking benchmark; not an authorization boundary."""

from __future__ import annotations

import argparse
from importlib.metadata import version
from pathlib import Path

from counselbot.evaluation import EVALUATION_CASES, evaluate_cases, write_private_report
from counselbot.retrieval import HybridRetriever, RERANK_MODEL, open_retriever


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Evaluation-only local reranking benchmark using fixed trusted contexts; "
            "not a production query or authorization interface."
        )
    )
    parser.add_argument(
        "--index",
        type=Path,
        default=Path("indexes/counselbot_qdrant"),
        help="Existing private generation-layout Qdrant index",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("artifacts/phase-4-evaluation.json"),
        help="Private JSON report path (created mode 0600)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    reranked = open_retriever(args.index)
    raw = HybridRetriever(
        reranked.client,
        reranked.collection_name,
        reranked.dense_model,
        reranked.sparse_model,
    )
    try:
        outcomes = evaluate_cases(raw, reranked, EVALUATION_CASES)
        model_dir = getattr(getattr(reranked.reranker, "model", None), "_model_dir", None)
        report = {
            "evaluation_scope": "fixed synthetic assignment queries; evaluation-only",
            "model": RERANK_MODEL,
            "model_snapshot": Path(model_dir).name if model_dir is not None else "unknown",
            "model_version": f"fastembed=={version('fastembed')}",
            "index_point_count": reranked.client.count(
                collection_name=reranked.collection_name,
                exact=True,
            ).count,
            "query_count": len(outcomes),
            "order_changed_count": sum(item["order_changed"] for item in outcomes),
            "expected_in_reranked_top_3_count": sum(
                item["expected_in_reranked_top_3"] for item in outcomes
            ),
            "queries": outcomes,
        }
        write_private_report(args.output, report)
    finally:
        reranked.client.close()
    print(
        f"wrote {len(outcomes)} fixed-query outcomes to {args.output} "
        f"with mode 0600"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
