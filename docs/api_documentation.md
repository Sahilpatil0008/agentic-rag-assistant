# API Documentation

Base URL: `/api` · Interactive docs: `/docs` (Swagger UI) · All request/response
bodies validated with Pydantic v2.

## Health

### `GET /api/health`
```json
{ "status": "ok", "llm_mode": "extractive|openai",
  "openai_configured": false, "tavily_configured": false,
  "database": "sqlite" }
```

## Research

### `POST /api/research`
Body:
```json
{ "question": "…", "sources": ["documents","web","database"],
  "session_id": "optional-uuid", "max_sub_questions": 5 }
```
Response `200`:
```json
{ "run_id": "…", "session_id": "…", "status": "completed|insufficient",
  "answer": "markdown…", "confidence": 0.0, "coverage": 0.0,
  "citations": [ { "id": "…", "source_type": "document", "source_name": "…",
                   "source_ref": "…", "page_number": 3, "snippet": "…" } ],
  "trace": [ { "step": 1, "node": "classifier", "action": "…",
               "status": "success", "duration_ms": 0,
               "evidence_count": 0, "grade": null, "retry_count": 0 } ],
  "plan": { "is_multi_hop": true, "rationale": "…", "sub_questions": ["…"] },
  "metrics": { "tokens": 0, "cost_usd": 0.0, "tool_calls": 2,
               "retries": 0, "duration_ms": 44 },
  "llm_mode": "extractive" }
```

### `POST /api/research/stream` — **live SSE**
Same body as above. Response is `text/event-stream`; one `data:` event per graph
node as it completes (real-time trace), then a final event:
```json
{ "type": "done", "run_id": "…", "status": "…", "answer": "…",
  "verification": { "verified": true, "evidence_coverage": 0.75 },
  "metrics": { … }, "evidence": [ … ], "plan": { … } }
```
Errors stream as `{ "type": "error", "detail": "…" }`.

### `GET /api/research` — list recent runs (50)
### `GET /api/research/{run_id}` — full run incl. evidence + metrics
### `GET /api/research/{run_id}/trace` — `{ trace: [...], plan: {...} }`
### `GET /api/research/{run_id}/stream` — replay a stored run as SSE

## Documents

### `POST /api/documents/upload` — multipart `file` (PDF/DOCX/TXT/CSV, ≤ 20 MB)
```json
{ "id": "…", "filename": "report.pdf", "file_type": "pdf",
  "status": "indexed", "chunk_count": 12 }
```
Duplicates (same content hash) are skipped with `"Duplicate skipped"`.

### `GET /api/documents` — list · `GET /api/documents/{id}` — detail + chunks
### `DELETE /api/documents/{id}` — removes document and its chunks

## Evaluation & analytics

### `POST /api/evaluate` — body `{ "system": "both|agentic|baseline", "category": "optional", "limit": null }`
### `GET /api/evaluate/results` — last 200 stored evaluation rows
### `GET /api/analytics/overview` — totals, averages, source distribution
### `GET /api/analytics/comparison` — `{ "agentic": {accuracy, avg_latency_ms, avg_tokens, avg_cost_usd, n}, "baseline": {…} }`

## Errors

Standard FastAPI shapes: `{ "detail": "…" }` with 400 (validation),
404 (missing resource), 422 (ingestion failure), 429 (rate limit),
500 (research failure — logged with structured logging).
