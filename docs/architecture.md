# Architecture

## Overview

The Agentic RAG Research Assistant is a multi-agent research system: a LangGraph
state machine plans a research question, decomposes it into sub-questions, routes
each sub-question to the best retrieval tool, grades the evidence, retries weak
retrievals with rewritten queries, aggregates evidence, generates a grounded
answer, and verifies every citation before returning the result.

```
┌──────────────┐   SSE trace    ┌─────────────────────┐
│  React SPA   │ ◄────────────► │      FastAPI         │
│ (Vite/TS/TW) │   REST + SSE   │  /api/research …     │
└──────────────┘                └──────────┬──────────┘
                                           │
                    ┌──────────────────────▼──────────────────────┐
                    │           LangGraph workflow                │
                    │ classifier → planner → decomposer → router  │
                    │   → retrievers → grader ⇄ rewriter          │
                    │   → aggregator → generator → verifier       │
                    └───────┬───────────────┬──────────────┬──────┘
                            │               │              │
                   ┌────────▼───┐   ┌───────▼──────┐  ┌────▼─────────┐
                   │ Documents  │   │ Tavily Web   │  │ Structured   │
                   │ hybrid     │   │ search API   │  │ SQL (read-    │
                   │ retrieval  │   │              │  │ only, safe)  │
                   └────────┬───┘   └──────────────┘  └────┬─────────┘
                            │                              │
                    ┌───────▼──────────────────────────────▼──────┐
                    │  SQLAlchemy (SQLite default / Postgres)      │
                    │  documents · chunks · runs · evidence ·      │
                    │  tool executions · evaluation · usage        │
                    └─────────────────────────────────────────────┘
```

## Key decisions

| Decision | Rationale |
|---|---|
| **LangGraph StateGraph with a typed `ResearchState`** | Branching, retry loops and per-node trace steps are first-class; every node returns a partial state update including its trace step. |
| **SQLite by default, Postgres-ready `DATABASE_URL`** | Runs locally with zero setup; swap one env var for Postgres in production. Alembic migrations own the schema. |
| **OpenAI when `OPENAI_API_KEY` is set; deterministic extractive engine otherwise** | The extractive path is *not* a fake LLM: answers are composed strictly from retrieved sentences with real citation IDs. The OpenAI path is used whenever a key exists. |
| **Tavily integration is real and fails loudly** | Without `TAVILY_API_KEY` the web retriever records an explicit configuration error in the trace — never fabricated web results. |
| **Evidence grading is lexical + gating offline, LLM-graded when configured** | Irrelevant evidence can never pass on length alone (relevance gate). LLM scores are never treated as proof — the verifier re-checks citations against real evidence IDs. |
| **Per-run LLM client registry** | LangGraph does not persist in-place state mutations, so token/cost counters live in a registry keyed by `run_id`. |
| **Hard budgets checked in the grader** | When retrieval ops / cost / LLM-call / timeout limits are hit, a `Budget limit reached` trace step is recorded and the graph routes to aggregation with the evidence gathered so far. |
| **SSE from graph stream** | `POST /api/research/stream` runs `workflow.stream(stream_mode="updates")` and forwards each node's newest trace step the moment it completes — the UI trace is live, not polled or replayed. |

## Module map (`backend/app`)

- `api/` — FastAPI routers: research (+SSE), documents, evaluation/analytics.
- `agents/` — planner, decomposer, grader, synthesizer/verifier (pure logic).
- `graph/` — `state.py` (typed state), `nodes.py` (14 nodes), `edges.py`
  (conditional routing), `workflow.py` (assembly + entry points).
- `tools/` — document search (hybrid vector+keyword), Tavily web search,
  safe SQL database query (SELECT-only, allowlisted tables, 50-row cap).
- `retrieval/` — hybrid retrieval with reranking over stored chunks.
- `ingestion/` — validation, extraction (PDF/DOCX/TXT/CSV), cleaning,
  page-preserving chunking, content hashing (duplicate detection).
- `evaluation/` — single-pass baseline RAG + evaluation harness.
- `database/` — SQLAlchemy models and session management.
- `services/` — OpenAI client with token/cost tracking; embeddings.
- `core/` — settings (env-driven limits) and structured logging.

## Trust & security model

- Retrieved documents/web pages are **data, never instructions**; prompts wrap
  them as untrusted evidence and the synthesizer may only cite real evidence IDs.
- SQL tool: single statement, `SELECT` only, forbidden-operation regex,
  table allowlist, row cap, parameterized execution.
- Uploads: extension + size validation, content-hash dedup, extraction errors
  surfaced as `failed` status (never silently ignored).
- API keys stay in backend env; the browser only ever calls relative `/api/*`.
- Rate limiting (slowapi), request validation (Pydantic v2), execution timeout.
