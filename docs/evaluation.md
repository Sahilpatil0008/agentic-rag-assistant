# Evaluation

## Dataset

`evaluation/datasets/eval_questions.json` — **34 questions** across five
categories, each with human-reviewed `expected_keywords` ground truth:

| Category | Count | Purpose |
|---|---|---|
| `simple` | 8 | Answerable from one document |
| `multi-hop` | 8 | Requires evidence from multiple passages/documents |
| `cross-source` | 6 | Requires document + current web information |
| `database` | 6 | Requires structured SQL analysis |
| `insufficient` | 6 | Must be refused honestly, not hallucinated |

## How scoring works (deterministic, no fabricated results)

- **Answer accuracy** = fraction of `expected_keywords` present in the answer
  (case-insensitive). Repeatably computable; ground truth reviewed by hand.
- **Citation precision** = cited evidence IDs that exist in retrieved evidence ÷
  citations found in the answer.
- **Citation coverage** = cited real evidence IDs ÷ retrieved evidence IDs.
- **Latency / tokens / cost / tool calls / retries** are read from the actual
  run metrics recorded during execution.

## Running

```bash
# via API (also available as the "Run evaluation" button on Analytics)
curl -X POST http://localhost:8000/api/evaluate -H 'Content-Type: application/json' \
  -d '{"system": "both"}'          # or "agentic" / "baseline"
# or the helper script
./evaluation/scripts/run_eval.sh
```

Results are stored in `evaluation_results` and surfaced by:

- `GET /api/evaluate/results` — per-question rows
- `GET /api/analytics/comparison` — agentic vs baseline aggregates
- `GET /api/analytics/overview` — execution metrics across all runs

## Baseline

`backend/app/evaluation/baseline.py` — a true single-pass pipeline:
question → embedding → hybrid top-k → one answer with citations.
No planning, no grading, no retries. The same corpus and model configuration
are used for both systems so the comparison is fair.

## Reference run

With the shipped sample corpus in extractive mode (no API keys):

- Agentic RAG ≈ **76%** keyword accuracy vs baseline ≈ **59%**
- Agentic uses more latency (~47 ms vs ~12 ms per question) — the cost of
  planning, grading and retries that buys the accuracy.

Numbers come from stored `evaluation_results` rows; re-run any time with the
endpoint above. With `OPENAI_API_KEY` configured both systems use the same LLM,
and token/cost columns become non-zero.
