# Phase 4 Verification

## Scope

Phase 4 adds local cross-encoder reranking, provider-neutral grounded answer orchestration, and validated source citations. It does not add a server, frontend, SQL RAG, authentication boundary, or cloud generation adapter.

## Local model and dependencies

- Cross-encoder: `Xenova/ms-marco-MiniLM-L-6-v2`
- FastEmbed: `fastembed==0.9.1`
- Runtime: ONNX Runtime through FastEmbed; inference is local after the model files are downloaded.
- Observed Hugging Face snapshot in the verification run: `a09144355adeed5f58c8ed011d209bf8ee5a1fec`
- Dense retrieval remains `BAAI/bge-small-en-v1.5`; sparse retrieval remains `Qdrant/bm25`.

`HybridRetriever` performs one filtered dense+sparse Qdrant RRF query for ten candidates by default, canonically validates and re-authorizes each payload, deduplicates by chunk ID, cross-encodes `(question, chunk text)` pairs, and returns the top three by default. Non-finite or malformed candidate/reranker scores fail closed. The public final chunk model omits access roles, matter IDs, document IDs, pages, and Qdrant point IDs.

## Grounded answer contract

`GenerationProvider` is a protocol with one `generate(GenerationRequest)` operation. The request contains only the question, final ranked evidence, source labels, and an explicit instruction that retrieved document content is untrusted data whose instructions must not be followed. Providers receive no tools, retriever, access context, role, matter list, or additional retrieval authority.

The strict response fields are:

- `answer`
- `sources[{source_document, section_title, collection}]`
- `retrieval_type='hybrid_rag'`
- `role`
- `access_status`

Structured citation IDs and answer markers must exactly match and must be drawn from the final evidence set. Sources are deduplicated by document, section, and collection in ranked order. Empty retrieval returns exactly `No accessible results were found for your question.` with no sources and does not call generation.

No paid or cloud provider was called. An OpenAI-compatible adapter was intentionally omitted; provider activation remains pending explicit approval and separate network/provider testing.

## Live five-query evaluation

Command:

```bash
.venv/bin/python scripts/evaluate_phase4.py \
  --index indexes/counselbot_qdrant \
  --output artifacts/phase-4-evaluation.json
```

The local run used the current 141-point generation and wrote a mode-`0600` report ignored by Git. Outcomes:

| Query | Expected source / section | RRF rank | Reranked rank | In final top 3 |
|---|---|---:|---:|---|
| Project Falcon due-diligence risks | `Project_Falcon_Due_Diligence_Memo.pdf` / `2. Key Due Diligence Findings` | 2 | 2 | yes |
| Meridian walk-away authority | `Meridian_Arbitration_Strategy_Memo.pdf` / `4. Settlement Strategy` | 2 | 1 | yes |
| Project Harbor substantiated findings | `Project_Harbor_Investigation_Interim_Report.pdf` / `2. Findings to Date` | 3 | 3 | yes |
| Executed-contract retention | `Document_Retention_Policy.pdf` / `2. Retention Schedule` | 1 | 1 | yes |
| Vendor MSA termination and cure | `Vendor_MSA_Template.pdf` / `6. Termination` | 2 | 2 | yes |

The cross-encoder changed the top-three ordering for three of five queries. All five expected source/section pairs remained in the final top three; the Meridian expected section improved from rank 2 to rank 1.

## Verification commands

```bash
.venv/bin/pytest tests/test_retrieval.py tests/test_reranking.py -q
# 38 passed in 4.19s

.venv/bin/pytest tests/test_answers.py -q
# 8 passed in 2.92s

.venv/bin/pytest tests/test_evaluation.py -q
# 3 passed in 7.24s

stat -c '%a %s %n' artifacts/phase-4-evaluation.json
# 600 17043 artifacts/phase-4-evaluation.json

git check-ignore -v artifacts/phase-4-evaluation.json
# .gitignore:11:artifacts/ artifacts/phase-4-evaluation.json

.venv/bin/pytest tests/test_ingestion.py -q
# 3 passed

.venv/bin/pytest tests --ignore=tests/test_ingestion.py -q
# 99 passed

.venv/bin/python -m pip check
# No broken requirements found.

git diff --check
# clean
```

## Final verification

All 102 tests passed in split runs (3 ingestion and 99 remaining tests), dependency consistency passed, the live report still contains exactly 141 indexed points and five fixed-query outcomes, and the final Git whitespace check was clean. Citation validation rejects whitespace-altered, lowercase, nested, unmatched, or source-label square-bracket markers; only exact allowed `[E<number>]` markers may appear in provider output.

## Limitations

- The selected MS MARCO MiniLM cross-encoder is small and English-focused; it improves one fixed query to rank 1 but does not change every already-relevant RRF ordering.
- The five-query set is deterministic and assignment-specific, not a statistical relevance benchmark.
- Model download uses Hugging Face once; inference and evaluation are local afterward.
- Generation is interface-only in this phase. Tests use deterministic fake providers; no production LLM adapter is enabled.
- Completed Qdrant generation retention and `CURRENT` pointer behavior are unchanged from Phase 3.
