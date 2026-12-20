# Agent Workflow

## Graph

```
START
  │
  ▼
classifier ──(multi-hop)──► planner ──► decomposer ──► router ◄─────────────┐
  │(simple)───────────────────────────────► router                          │
  │                                 │                                       │
  │                    ┌────────────┼────────────┐                          │
  │                    ▼            ▼            ▼                          │
  │          document_retriever  web_retriever  database_retriever          │
  │                    └────────────┼────────────┘                          │
  │                                 ▼                                       │
  │                              grader ──(budget exhausted)──► aggregator  │
  │                          │          │                                   │
  │            (retry & < max)│          │(sufficient or retries exhausted) │
  │                          ▼          │                                   │
  │                       rewriter ─────┘ (loop back to router) ────────────┤
  │                          │(next task)──────────────────────────────────►│
  │                                                                       │
  ▼ ◄──────────────────────────────────────────────────────────────────────┘
aggregator ──► generator ──► verifier ──► END
```

All node code lives in `app/graph/nodes.py`; routing predicates in
`app/graph/edges.py`; the typed state in `app/graph/state.py`.

## Nodes

| Node | Responsibility |
|---|---|
| **classifier** | Calls the planner's classifier (LLM or heuristic): simple vs multi-hop, with rationale. Emits trace step 1. |
| **planner** | Generates the research plan: sub-questions, expected evidence, source preference per task, capped at `MAX_SUB_QUESTIONS`. |
| **decomposer** | Turns the plan into independent, typed research tasks with dependency metadata. |
| **router** | Chooses the tool for the current task: explicit preference > structured-data keywords (sales/table/records → database) > recency keywords (latest/news → web) > documents. Records the choice in the trace. |
| **document_retriever** | Hybrid search over indexed chunks (vector + keyword + rerank), returns passages with document name and page number. |
| **web_retriever** | Tavily search with URL/title/snippet metadata. Missing key → recorded `error` trace step with the configuration message. |
| **database_retriever** | Deterministic safe SQL built from the sub-question, executed read-only against allowlisted tables. |
| **grader** | Grades relevance/coverage/confidence (Pydantic `GradeResult`), decides retry, and enforces hard budgets (`Budget limit reached` step). |
| **rewriter** | Rewrites the sub-question into focused search terms, increments the retry counter (max 2). |
| **aggregator** | Combines all collected evidence, records source mix. |
| **generator** | Synthesizes the answer — OpenAI with evidence-only instructions, or extractive composition from retrieved sentences with `[evidence-id]` citations. |
| **verifier** | Re-checks every citation ID against retrieved evidence; flags unknown citations; sets final status `completed` / `insufficient`. |

## Conditional edges

- `classifier → {planner | router}` by `is_multi_hop`
- `router → retriever` by chosen source key
- `grader → {rewriter | next_task | aggregator}` by grade, retry count, budget
- `rewriter → router` (retry loop)

## Retry policy

1. Grade below `EVIDENCE_THRESHOLD` (default 0.55) ⇒ `retry_recommended`.
2. Rewriter produces a focused query; retrieval runs again; grade recomputed.
3. After `MAX_RETRIES_PER_SUBQ` (2) attempts the graph moves on — the final
   answer is generated only from evidence that passed, or the system returns an
   explicit **insufficient evidence** response.

## Budget enforcement

Checked after every grade: retrieval operations ≥ `MAX_RETRIEVAL_OPS`,
cost ≥ `COST_BUDGET_USD`, LLM calls ≥ `MAX_LLM_CALLS`, or elapsed ≥
`REQUEST_TIMEOUT_S`. On breach the graph stops researching (trace step
`Budget limit reached — stopping further research`) and answers from the
evidence gathered so far. Limits are never silently exceeded.

## Trace

Every node appends a step: `step, node, action, status, detail, duration_ms,
evidence_count, grade, retry_count, timestamp`. Steps are:

- streamed live over `POST /api/research/stream` (SSE, one event per node), and
- persisted with the run (`GET /api/research/{id}/trace`).
