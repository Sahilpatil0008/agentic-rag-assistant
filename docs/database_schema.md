# Database schema

Application data lives in PostgreSQL (with pgvector) or SQLite. Migrations are in `backend/migrations` and run on start.

```mermaid
erDiagram
  users ||--o{ documents : owns
  users ||--o{ research_sessions : owns
  documents ||--o{ document_chunks : "split into"
  documents ||--o{ datasets : "contains tables"
  research_sessions ||--o{ research_runs : has
  research_sessions ||--o{ research_messages : has
  research_runs ||--o{ research_tasks : "sub-questions"
  research_runs ||--o{ evidence : collected
  research_runs ||--o{ trace_steps : recorded
  research_runs ||--o{ tool_executions : called
  research_runs ||--|| usage_metrics : used
  evaluation_runs ||--o{ evaluation_results : has
  research_runs |o--o| evaluation_results : "scored as"
```

| Table | Holds |
| --- | --- |
| `users` | One local user. Present so that accounts can be added without a schema change. |
| `documents` | File name, type, size, content hash (blocks duplicates), status, stage, page count, error |
| `document_chunks` | Passage text, page number and embedding (`vector(768)` on PostgreSQL, float32 bytes on SQLite) |
| `datasets` | Name, columns and row count of each table found in a file |
| `research_sessions`, `research_messages` | A conversation and its questions and answers |
| `research_runs` | Question, options, status, answer, plan, verification report, counters, duration |
| `research_tasks` | Each sub-question with its source, dependencies, retries and grade |
| `evidence` | Passage or query result, citation number, page, scores, whether it was cited |
| `trace_steps` | One row per executed step, exactly as streamed |
| `tool_executions` | One row per search or query, for reporting |
| `usage_metrics` | Model, calls, input and output tokens, cost |
| `evaluation_runs`, `evaluation_results` | Configuration, progress and one scored row per question and system |

Deleting a document removes its passages and tables. Deleting a run removes its tasks, evidence, trace and usage. Past
runs keep the evidence they quoted, even after the file is deleted.

Two more files sit in `DATA_DIR`:

- `datasets.db` holds the tables extracted from uploaded files. It is the only database the agent can query.
- `checkpoints.db` holds LangGraph state for unfinished runs and is cleared when a run completes.
