# Database Schema

Engine: **SQLite by default**, PostgreSQL via `DATABASE_URL`. Schema is owned by
**Alembic** (`backend/migrations/versions/fb295bde74ee_initial_schema.py`).

## Entity-relationship overview

```
User 1──* ResearchSession 1──* ResearchMessage
                │
                │ 1
                ▼ *
          ResearchRun 1──* ResearchTask
                │ 1            │
                ├──* Evidence  │ (task_index links evidence to its task)
                ├──* ToolExecution
                ├──* UsageMetrics
                └──* EvaluationResult (via question_id, system)

Document 1──* DocumentChunk
```

## Tables

| Table | Purpose | Key columns |
|---|---|---|
| `users` | Placeholder identity for multi-user deployments | `id`, `email` (unique), `created_at` |
| `documents` | Uploaded files | `id` (uuid), `filename`, `file_type`, `file_size`, `status` (`indexing/indexed/failed`), `content_hash` (unique → dedup), `chunk_count`, `error`, timestamps |
| `document_chunks` | Indexed text units | `id`, `document_id` FK (cascade), `chunk_index`, `page_number`, `text`, `embedding` (JSON vector), `metadata_json` |
| `research_sessions` | One per conversation/thread | `id`, `title`, timestamps |
| `research_messages` | User/assistant turns | `id`, `session_id` FK, `role`, `content`, `created_at` |
| `research_runs` | One per research request | `id`, `session_id` FK, `question`, `status`, `answer`, `confidence`, `coverage`, `model`, `llm_mode`, `input/output/total_tokens`, `estimated_cost_usd`, `tool_calls`, `retries`, `duration_ms`, `trace_json`, `plan_json` |
| `research_tasks` | Decomposed sub-questions | `id`, `run_id` FK, `task_index`, `question`, `expected_evidence`, `chosen_source`, `status` |
| `evidence` | Every retrieved item (the citation table) | `id` (uuid = the citation ID), `run_id` FK, `source_type` (`document/web/database`), `source_name`, `source_ref` (path/URL/SQL), `page_number`, `text`, `retrieval_score`, `created_at` |
| `tool_executions` | One row per tool call | `id`, `run_id` FK, `tool_name`, `query`, `status`, `result_count`, `duration_ms` |
| `evaluation_results` | Stored evaluation rows | `question_id`, `category`, `system` (`agentic/baseline`), `answer`, `accuracy`, `citation_precision`, `citation_coverage`, `retrieval_relevance`, `latency_ms`, `tokens`, `cost_usd`, `tool_calls`, `retries` |
| `usage_metrics` | Token/cost ledger | `run_id` FK, `model`, `input_tokens`, `output_tokens`, `cost_usd` |

All FKs cascade on delete (deleting a document removes its chunks; deleting a
run removes its evidence/trace). Indexed: every FK column plus
`research_runs(session_id)`, `research_runs(created_at)`, `documents(content_hash)`.

## Structured research datasets

Three allowlisted read-only tables are seeded from `sample_data/datasets/`:

- `sample_sales(product_name, region, quantity, revenue)`
- `sample_products(product_name, category, price)`
- `sample_customers(customer_name, region, segment)`

The database tool can only `SELECT` from these tables (single statement,
forbidden-operation filter, 50-row cap).

## Migrations

```bash
cd backend
alembic revision --autogenerate -m "change description"   # generate
alembic upgrade head                                      # apply
```

`migrations/env.py` reads `settings.database_url`, so migrations target the
same database as the app.
