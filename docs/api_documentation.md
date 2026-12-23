# API

Interactive documentation is at <http://localhost:8000/docs> while the app is running.

## Research

| Method and path | Purpose |
| --- | --- |
| `POST /api/research` | Start a run. Returns `202` with `run_id` and `session_id`. |
| `GET /api/research?q=&limit=&offset=` | List runs, newest first |
| `GET /api/research/{id}` | Everything about a run: answer, plan, tasks, evidence, trace, usage |
| `GET /api/research/{id}/trace` | Plan and trace only |
| `GET /api/research/{id}/stream` | Live events (SSE) |
| `POST /api/research/{id}/cancel` | Stop a run |
| `POST /api/research/{id}/resume` | Continue a stopped, interrupted or failed run |
| `GET /api/research/{id}/export` | Markdown report with sources and trace |
| `DELETE /api/research/{id}` | Delete a run |

```bash
curl -X POST http://localhost:8000/api/research -H "Content-Type: application/json" -d '{
  "question": "Which region sold the most units in Q1 2026, and who manages that region?",
  "options": {"sources": ["documents", "database"], "limits": {"max_retries": 1}}
}'
```

Only `question` is required.

| Field | Default | Notes |
| --- | --- | --- |
| `system` | `agentic` | or `baseline` |
| `session_id` | new session | Pass an earlier one to ask a follow-up |
| `options.sources` | documents, database | Add `web` to allow internet search |
| `options.document_ids`, `options.datasets` | all | Limit research to these files or tables |
| `options.model` | `LLM_MODEL` | Any installed Ollama model |
| `options.limits` | see [workflow](workflow.md#limits) | `max_sub_questions`, `max_retries`, `max_retrieval_ops`, `max_llm_calls`, `token_budget`, `cost_budget_usd`, `timeout_s`, `top_k` |

### Stream events

Each event is one JSON object. Earlier steps are replayed first, so reconnecting is safe.

```json
{"type": "step", "step": 6, "node": "grader", "action": "Evidence sufficient", "status": "success",
 "duration_ms": 4710, "detail": "...", "query": "...", "source": "", "evidence_count": 1, "grade": 0.994,
 "retry_count": 0, "task": 0}
{"type": "token", "text": "South "}
{"type": "done", "run_id": "...", "status": "completed"}
```

A step is sent with status `running` when it starts, then again as `success`, `warning` or `error`.

## Files and tables

| Method and path | Purpose |
| --- | --- |
| `POST /api/documents/upload` | Multipart field `file`. Returns `202`; indexing continues in the background. |
| `POST /api/documents/samples` | Index the bundled sample files |
| `GET /api/documents`, `GET /api/documents/{id}` | Status, counts, and the stored passages |
| `DELETE /api/documents/{id}` | Remove a file with its passages and tables |
| `GET /api/datasets`, `GET /api/datasets/{table}/preview` | Tables found in files, and their first rows |

## Evaluation, analytics and system

| Method and path | Purpose |
| --- | --- |
| `POST /api/evaluate` | `{"system": "both", "category": null, "web": false}`. Runs in the background. |
| `POST /api/evaluate/stop` | Stop it |
| `GET /api/evaluate/results` | Progress and per-question results |
| `GET /api/analytics/overview`, `/comparison` | Usage figures, and agent versus baseline |
| `GET /api/health` | `ok`, or `degraded` when the models are not ready |
| `GET /api/system` | Models, limits and configuration |
| `POST /api/system/models/pull` | Download a model through Ollama (SSE progress) |

## Errors

Errors are `{"detail": "..."}` with a message meant for people.

| Status | Meaning |
| --- | --- |
| 403, 400 | Request from another web site, or an unknown host name |
| 404 | Not found |
| 409 | Not possible in the current state, for example no indexed files |
| 413, 422 | File too large, or invalid input |
| 429 | Too many requests |
| 503 | Ollama is not running or a model is missing. The message contains the fix. |
