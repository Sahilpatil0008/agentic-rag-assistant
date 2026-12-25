# Architecture

```mermaid
flowchart LR
  UI[React app] -- REST and SSE --> API[FastAPI]
  API --> RM[Run manager]
  RM --> G[LangGraph workflow]
  G --> DS[Document search]
  G --> DB[Database query]
  G --> WS[Web search]
  G -- chat, embeddings --> O[(Ollama, local models)]
  DS --> P[(PostgreSQL + pgvector or SQLite)]
  DB --> D[(datasets.db, read-only)]
  WS --> I[SearXNG, DuckDuckGo, Wikipedia, Bing or news feeds]
  RM --> P
  RM --> C[(checkpoints.db)]
```

## Decisions

**Local models only.** One small instruct model does all language work and one embedding model does retrieval. A 4B model
is slow on a CPU and less reliable than a hosted one, and the design works around both:

- Few, short calls. Routing between nodes, budgets, dependency handling, citation numbering and most checks are code.
- Every structured reply is constrained to a JSON schema during decoding, then validated again with Pydantic.
- Schema fields are named so that alphabetical order is reasoning order, because Ollama emits keys alphabetically.
  `analysis` comes before `multi_hop`, and `found` before `sufficient`.
- Evidence is placed first in the prompt and rendered identically for grading, writing and verifying, so Ollama can
  reuse its cached prompt state.

**One process.** The API also serves the built web app. Live runs, their streams and the rate limiter are held in
memory, so run exactly one worker. Runs execute one at a time by default (`MAX_CONCURRENT_RUNS`), because parallel
generation on one CPU or GPU only slows each run.

**Two databases.** Application data uses PostgreSQL + pgvector (HNSW and full-text indexes) or SQLite (exact in-memory
vector search and BM25). Tables from uploaded files always go into a separate SQLite file. The research agent can only
reach that file, and only read-only, so generated SQL can never touch application data.

**Background runs.** `POST /api/research` returns at once. The stream endpoint replays stored steps and then follows
live ones, so a page reload loses nothing. LangGraph checkpoints after every node, which is what makes resume work.

## Retrieval

1. Embed the query and take the 30 nearest passages.
2. Take the 30 best keyword matches (BM25 with spelling correction on SQLite, full-text search on PostgreSQL).
3. Fuse both rankings with reciprocal rank fusion.
4. Rerank the top 20 with a local cross-encoder. If it is unavailable, use a blend of similarity and term coverage.

## Security

| Risk | Control |
| --- | --- |
| Prompt injection in files or pages | Evidence is tag-fenced, tags inside it are stripped, and the system prompt marks it as data. Only code chooses tools, and claims are checked against evidence. |
| Destructive or snooping SQL | AST allow-list (one `SELECT`, known tables), bound string literals, read-only file mode, SQLite authorizer, 5 s limit, 50-row cap |
| Requests to internal services through web search | Only public addresses on ports 80 and 443, re-checked on every redirect, 2 MB cap per page |
| Malicious uploads | Extension and signature checks, size, page and unpacked-size limits; macros and scripts are never run |
| Other web sites driving the local API | Origin check on writes, host allow-list against DNS rebinding |
| Runaway work | Limits on searches, model calls, tokens, time and cost, plus rate limits |

Two limits to know about. The address check and the download resolve DNS separately, so a hostile DNS server could in
theory answer differently each time. And no prompt defence is perfect: the real protection is that the model has no tool
that can change or send anything.

## Accuracy safeguards, in order

1. The classifier and planner see the passages closest to the question, so routing reflects what the files contain.
2. The grader combines measured signals with a yes/no judgement and rejects weak evidence.
3. The verifier names the evidence behind each claim. Code confirms that evidence exists and holds every figure.
4. Claims that fail are removed. If that drops a whole sub-question, its best evidence sentence is quoted word for word.
   If no claim survives, the answer is withheld and the related passages are shown.
