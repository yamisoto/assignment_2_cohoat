import json
import stat
import subprocess
from pathlib import Path

from counselbot.evaluation import EVALUATION_CASES, evaluate_cases, write_private_report
from counselbot.retrieval import RerankedChunk, SearchResult


def test_evaluation_report_has_five_fixed_queries_and_private_mode(tmp_path):
    assert len(EVALUATION_CASES) == 5
    assert all(case.expected_source_document for case in EVALUATION_CASES)
    assert all(case.expected_section_title for case in EVALUATION_CASES)

    output = tmp_path / "phase-4-evaluation.json"
    report = {
        "model": "Xenova/ms-marco-MiniLM-L-6-v2",
        "model_version": "fastembed==0.9.1",
        "index_point_count": 141,
        "queries": [],
    }

    write_private_report(output, report)

    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    assert json.loads(output.read_text(encoding="utf-8")) == report


def test_evaluate_cases_compares_rrf_and_reranked_order():
    case = EVALUATION_CASES[0]
    expected_payload = {
        "source_document": case.expected_source_document,
        "section_title": case.expected_section_title,
        "collection": "contracts",
        "chunk_id": "EXPECTED:0001",
    }
    other_payload = {
        "source_document": "Other.pdf",
        "section_title": "Other",
        "collection": "general",
        "chunk_id": "OTHER:0001",
    }

    class FakeRawRetriever:
        def search(self, question, context, *, limit, prefetch_limit):
            assert question == case.question
            assert context is case.context
            assert (limit, prefetch_limit) == (10, 10)
            return (
                SearchResult(id=1, score=0.9, payload=other_payload),
                SearchResult(id=2, score=0.8, payload=expected_payload),
            )

    class FakeRerankedRetriever:
        def search(self, question, context, *, candidate_limit, top_n):
            assert question == case.question
            assert context is case.context
            assert (candidate_limit, top_n) == (10, 3)
            return (
                RerankedChunk(
                    chunk_id="EXPECTED:0001",
                    text="Expected\nRelevant evidence.",
                    source_document=case.expected_source_document,
                    section_title=case.expected_section_title,
                    collection="contracts",
                    rrf_score=0.8,
                    rerank_score=0.95,
                ),
                RerankedChunk(
                    chunk_id="OTHER:0001",
                    text="Other\nLess relevant evidence.",
                    source_document="Other.pdf",
                    section_title="Other",
                    collection="general",
                    rrf_score=0.9,
                    rerank_score=0.1,
                ),
            )

    outcomes = evaluate_cases(FakeRawRetriever(), FakeRerankedRetriever(), (case,))

    assert outcomes == [
        {
            "case_id": case.case_id,
            "question": case.question,
            "expected": {
                "source_document": case.expected_source_document,
                "section_title": case.expected_section_title,
            },
            "rrf_order": [other_payload, expected_payload],
            "reranked_order": [expected_payload, other_payload],
            "expected_rank_rrf": 2,
            "expected_rank_reranked": 1,
            "order_changed": True,
            "expected_in_reranked_top_3": True,
        }
    ]


def test_evaluation_only_cli_is_available():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [str(root / ".venv/bin/python"), str(root / "scripts/evaluate_phase4.py"), "--help"],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "evaluation-only" in result.stdout.lower()
    assert "--index" in result.stdout
    assert "--output" in result.stdout
