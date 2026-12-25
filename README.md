# Agentic RAG Research Assistant

Ask a question about your own files. The assistant plans the research, picks a source for each part, grades what it
finds, searches again when the evidence is weak, and writes an answer in which every claim links to the passage it came
from. **All AI models run on your computer. There is no API key anywhere in this project.**

![A finished research run](docs/images/run.png)

## What it does

- **Plans.** Complex questions are split into sub-questions, and later ones can use the answers to earlier ones.
- **Chooses tools.** Hybrid search over documents, read-only SQL over tables found inside your PDF, Word and CSV files,
  and optional web search that needs no key.
- **Grades and retries.** Weak evidence triggers a rewritten query or a different source, up to a limit you set.
- **Checks itself.** Each claim is compared with the evidence. Wrong citations are corrected and unsupported claims are
  removed. If nothing survives, it says so instead of guessing.
- **Shows its work.** The plan, every tool call, every grade and every retry stream to the screen and are stored.
- **Stops safely.** Searches, model calls, tokens, time and cost all have hard limits. Interrupted runs can be resumed.
- **Measures itself.** A 36-question evaluation compares the agent with a single-pass RAG baseline.

## Start it

You need [Python 3.11+](https://www.python.org/downloads/), [Ollama](https://ollama.com/download) (runs the models), and
[Node.js 20+](https://nodejs.org) if `frontend/dist` does not exist yet. Plan for 8 GB of RAM and 5 GB of disk space.

```bash
python run.py
```

The first start installs packages and downloads about 2.8 GB of models. Then open <http://localhost:8000>, choose
**Load samples**, and try one of the example questions.

### Share it with a public link

```bash
python run.py --share
```

This prints a temporary public address and a password. The models and your files stay on this computer. It needs the free
program `cloudflared`; see [docs/deployment.md](docs/deployment.md#sharing-it-with-other-people).

### With Docker instead

This runs PostgreSQL with pgvector, Ollama and the app. Nothing else needs to be installed.

```bash
docker compose up --build
```

See [docs/deployment.md](docs/deployment.md) for GPU use, private web search, sharing on a network and backups.

## Models

| Job | Default | Size | Licence |
| --- | --- | --- | --- |
| Planning, SQL, grading, writing, checking | `qwen3:4b-instruct` | 2.5 GB | Apache 2.0 |
| Embeddings | `nomic-embed-text` | 0.3 GB | Apache 2.0 |
| Reranking (optional) | `ms-marco-MiniLM-L-6-v2`, runs inside the app | 0.1 GB | Apache 2.0 |

Any Ollama chat model can be selected in Settings. Larger models reason better. Avoid
smaller ones such as `qwen3:1.7b`: it was faster in our tests but gave wrong answers with confidence.

**Speed.** On a 4-core CPU without a GPU, answers took between 30 seconds and 2 minutes. A GPU or an Apple silicon Mac
is much faster. Each run shows its own timing.

### Fast engine

Set `ENGINE=fast` in `.env` for a server that is too small for a language model. Two small models run inside the app
(`roberta-base-squad2`, CC BY 4.0, finds the answer in a passage; `nomic-embed-text-v1.5` searches), and Ollama is not
needed. Answers are quoted sentences and calculated numbers, never written text. "Explain this file" or "what are the
projects" shows the matching sections of a file, for example of a resume. The
[Streamlit version](docs/deployment.md#streamlit-community-cloud) uses it.

| Fast engine, 2 CPU threads, 25 December 2026 | Correct | Average time |
|---|---|---|
| The same 36 questions as below | 94.4% | 2.5 s |
| 24 new questions about two new files, run once | 75% | 0.6 s |

The rules were tuned on the 36 questions, so **the second row is the better guide for your own files**. Of its 6 misses, 4
said that there was no answer, and 2 quoted a sentence that does not answer the question.

## Results

Measured on 23 December 2026 with the 36 questions in `evaluation/datasets`, `qwen3:4b-instruct`, the reranker on, and a
4-core CPU. Each question ran once per system.

| | Agentic RAG | Single-pass baseline |
|---|---|---|
| **Accuracy, all questions** | **95.8%** | **68.1%** |
| Simple (8) | 100% | 100% |
| Multi-hop (8) | 93.8% | 75.0% |
| Document plus web (6) | 83.3% | 83.3% |
| Database (8) | 100% | 43.8% |
| Unanswerable, must refuse (6) | 100% | 33.3% |
| Citation precision | 98.9% | 96.0% |
| Average time | 82 s | 20 s |
| Average tokens | 4,573 | 1,138 |
| API cost | $0 | $0 |

How to read this:

- **The score is probably a little flattering.** An earlier run scored 87.5%. Its mistakes led to general fixes, such as
  rejecting a query that ignores the year in the question, and the same questions were then used again. Expect lower
  accuracy on your own files, and measure it with your own questions.
- **The agent is about four times slower.** For simple lookups the baseline is just as accurate.
- **The baseline has no web tool.** Facts from the web that it got right came from the model's memory, without a source.
- **Later recheck.** After changes on 24 December, 18 of the questions (all multi-hop and database ones, plus two others)
  ran again and scored 92.6%, against 97.2% for the same questions above. One lost point is only wording ("two" instead of
  "2"); in another the answer left out the revenue figure.
- Web questions depend on live search results, so their scores can change between runs.

Repeat it with `evaluation/scripts/run_eval.sh`. The full output is in `evaluation/results/`.

## Privacy and safety

- Files, questions and answers stay on your machine. Web search is off by default. When you turn it on for a question,
  the search query goes to DuckDuckGo, Wikipedia or Bing (or your own SearXNG) and the result pages are downloaded. The
  fast engine also asks Google News and Bing News when a question is about news or a certain day.
- Retrieved text is treated as untrusted data. It is sanitised, fenced off in the prompt, and can never trigger a tool.
- Generated SQL is parsed and restricted to one `SELECT` over known tables, then runs on a read-only connection with a
  time limit.
- There are no accounts. The app listens on this computer only and refuses requests from other web sites. `--share` adds
  one password for everyone; people who have it can see, add and delete all files.

## Develop

```bash
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
```

```bash
cd backend && uvicorn app.main:app --reload
```

```bash
cd frontend && npm install && npm run dev
```

The tests replace only the model server, so they need neither Ollama nor the internet:

```bash
cd backend && pytest && ruff check .
```

To run the same tests on PostgreSQL, set `TEST_DATABASE_URL=postgresql+asyncpg://user:pass@localhost/empty_db`.

## Layout

```
backend/app/
  fast/         the fast engine: question splitting, tables to SQL, reader model
  agents/       planner, SQL writer, grader, answer writer and verifier, prompts
  graph/        LangGraph state, nodes and wiring
  tools/        document search, database query, web search
  retrieval/    hybrid search, keyword scoring, reranker
  ingestion/    file validation, extraction, chunking
  services/     Ollama client, budgets, run lifecycle, dataset store
  evaluation/   baseline, metrics, runner
  api/          HTTP endpoints
frontend/src/   React app
evaluation/     question set and results
sample_data/    fictional company files to try
```

More: [architecture](docs/architecture.md) · [workflow](docs/workflow.md) · [database](docs/database_schema.md) ·
[API](docs/api_documentation.md) · [evaluation](docs/evaluation.md) · [deployment](docs/deployment.md)

## Known limits

- A 4-billion-parameter model makes mistakes on subtle reasoning. The verifier catches many of them, not all.
- Scanned PDFs need OCR first.
- The search services have no official free API and may rate-limit you. Use the bundled SearXNG for regular web research.
- The app runs as one process for one person or a small trusted team.
