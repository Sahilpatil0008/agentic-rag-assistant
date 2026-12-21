# Agentic RAG Research Assistant

A production-inspired **multi-agent RAG research platform**: it plans complex
research questions, decomposes them into sub-questions, routes each to the right
retrieval tool (documents / web / structured database), grades the evidence,
retries weak retrievals with rewritten queries, and generates an answer whose
citations are verified against the actual retrieved sources — with a **live
execution trace** streamed to the UI while the agent works.

> No mock core features. Every trace step, score, citation and metric shown in
> the UI comes from real backend execution. Missing API keys produce explicit
> configuration errors — never fabricated responses.

---

## Quick start (local)

**Requirements:** Python 3.11+, Node 20+

```bash
# 1. Backend
cd backend
pip install -r requirements.txt
alembic upgrade head          # create schema
python -m app.utils.seed      # index sample documents + seed SQL datasets
uvicorn app.main:app --host 0.0.0.0 --port 8000

# 2. Frontend (new terminal)
cd frontend
npm install
npm run dev                   # http://localhost:5173 (proxies /api → :8000)
```

**Docker:**

```bash
docker compose up --build
# backend :8000  ·  frontend :5173
```

**Configuration:** copy `.env.example` → `.env`.

| Key | Effect when set | Effect when unset |
|---|---|---|
| `OPENAI_API_KEY` | LLM planning, grading, generative answers | Deterministic extractive engine (real retrieval, evidence-only answers) |
| `TAVILY_API_KEY` | Live web search | Web tool records an explicit config error in the trace |
| `DATABASE_URL` | Any SQLAlchemy URL (Postgres ready) | Local SQLite |

---

## What it does

```
Question → Classification (simple | multi-hop)
        → Research plan + decomposition (≤5 sub-questions)
        → Tool routing (documents | web | database)
        → Retrieval → Evidence grading (relevance/coverage/confidence)
              ↳ insufficient → query rewrite → retry (≤2 per sub-question)
        → Aggregation → Grounded answer with [evidence-id] citations
        → Verification (every citation must resolve to retrieved evidence)
        → Final response + full trace
```

- **Live trace (SSE):** each graph node emits its step the moment it runs —
  planner decisions, tool choices, evidence counts, grades, retries, verification.
- **NLP-robust retrieval:** queries are spell-corrected against the corpus
  vocabulary (bounded edit distance), stemmed, and ranked with BM25 fused into
  the vector score — *"What is retrival augmentd generation?"* still finds and
  answers from the right document.
- **Hard budgets:** retrieval ops (15), LLM calls, token/cost budgets, timeout.
  On breach the run stops researching and answers from evidence gathered so far,
  recording a `Budget limit reached` step.
- **Honest insufficiency:** when evidence doesn't support an answer, the system
  says so instead of hallucinating; status is `insufficient`.
- **Baseline comparison:** a true single-pass RAG pipeline runs the same corpus
  for accuracy / latency / cost comparison.

## Acceptance scenarios (all verified)

| # | Scenario | Where |
|---|---|---|
| 1 | Simple document QA with page-level citations | Upload → Research |
| 2 | Multi-hop decomposition across documents | Planner + 2+ retriever steps in trace |
| 3 | Cross-source (document + web) with separate citations | Router selects both tools |
| 4 | Weak evidence → rewrite → retry (recorded) | `rewriter` steps + retry badges |
| 5 | Safe read-only SQL over structured data | `database_retriever` + real rows |
| 6 | Unsupported question → honest refusal | status `insufficient` |
| 7 | Budget limit stops research | `MAX_RETRIEVAL_OPS=2` test |
| 8 | Agentic vs baseline comparison | Analytics page / `POST /api/evaluate` |
| 9 | Every step visible in the trace | `GET /api/research/{id}/trace` |
| 10 | Persistence across restart | SQLite — restart backend, data remains |

## Evaluation

34 questions (simple / multi-hop / cross-source / database / insufficient) with
human-reviewed keyword ground truth. Reference run in extractive mode:

**Agentic RAG ≈ 76% accuracy vs single-pass baseline ≈ 59%.**

```bash
./evaluation/scripts/run_eval.sh          # or the Analytics "Run evaluation" button
```

See `docs/evaluation.md` for scoring methodology.

## API

Interactive Swagger at **`/docs`**. Highlights:

```
POST /api/research              POST /api/research/stream (live SSE)
GET  /api/research/{id}         GET  /api/research/{id}/trace
POST /api/documents/upload      GET/DELETE /api/documents[/{id}]
POST /api/evaluate              GET  /api/evaluate/results
GET  /api/analytics/overview    GET  /api/analytics/comparison
GET  /api/health
```

Full details in `docs/api_documentation.md`.

## Project structure

```
agentic-rag-assistant/
├── backend/
│   └── app/
│       ├── api/           # FastAPI routers (research+SSE, documents, analytics)
│       ├── agents/        # planner · decomposer · grader · synthesizer
│       ├── graph/         # LangGraph state · nodes · edges · workflow
│       ├── tools/         # document search · Tavily web · safe SQL
│       ├── retrieval/     # hybrid vector+keyword retrieval with reranking
│       ├── ingestion/     # PDF/DOCX/TXT/CSV → validated, chunked, embedded
│       ├── evaluation/    # baseline RAG + evaluation harness
│       ├── database/      # SQLAlchemy models + sessions
│       ├── services/      # OpenAI client (token/cost tracking) · embeddings
│       ├── core/          # env settings · structured logging
│       └── main.py
│   ├── tests/             # pytest (ingestion, tools, API integration)
│   ├── migrations/        # Alembic
│   └── requirements.txt
├── frontend/              # React · TypeScript · Vite · Tailwind v4 · Recharts
│   └── src/{components,pages,layouts,services,context,types}/
├── evaluation/
│   ├── datasets/eval_questions.json   # 34 questions
│   ├── scripts/run_eval.sh
│   └── results/
├── sample_data/{documents,datasets}/   # demo corpus + SQL tables
├── docs/                 # architecture · workflow · schema · evaluation · API
├── docker-compose.yml
├── .env.example
└── README.md
```

## Tests

```bash
cd backend
python -m pytest tests/ -v     # ingestion · SQL safety · grader · API integration
```

## Documentation

- `docs/architecture.md` — system design & decisions
- `docs/workflow.md` — graph nodes, conditional edges, retry/budget policy
- `docs/database_schema.md` — ER diagram, tables, migrations
- `docs/evaluation.md` — dataset, scoring, baseline
- `docs/api_documentation.md` — endpoint reference
- `docs/deployment.md` — Docker/VPS, Render+Vercel, HTTPS/SSE proxy config

## Security & reliability

Env-based secrets (never shipped to the browser) · file type/size validation ·
SELECT-only allowlisted SQL with row caps · prompt-injection-aware evidence
handling (retrieved text is data, never instructions) · rate limiting · request
timeouts · structured logging · no silent error swallowing.
