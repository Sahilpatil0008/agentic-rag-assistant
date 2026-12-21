# Deployment Guide

The project is deployment-ready: two containers (FastAPI + Vite), an env-driven
config, Alembic-managed schema, health checks, and SQLite-by-default with a
Postgres switch.

## Option 1 — Docker Compose (any VPS / cloud VM)

```bash
git clone <your-repo-url> && cd agentic-rag-assistant
cp .env.example .env
# edit .env: set OPENAI_API_KEY / TAVILY_API_KEY for full features
docker compose up --build -d
docker compose ps          # both services healthy?
```

| Service | Port | Notes |
|---|---|---|
| `backend` | 8000 | runs `alembic upgrade head` → `seed` → `uvicorn` on start |
| `frontend` | 5173 | Vite dev/preview server, proxies `/api` → `backend` |

Data persistence: the `rag-data` volume holds the SQLite database
(`DATABASE_URL=sqlite:///./data/agentic_rag.db` inside the container).

### Put HTTPS in front (recommended for sharing)

```nginx
# /etc/nginx/sites-available/rag.example.com
server {
    listen 443 ssl http2;
    server_name rag.example.com;
    ssl_certificate     /etc/letsencrypt/live/rag.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/rag.example.com/privkey.pem;

    location / { proxy_pass http://127.0.0.1:5173; proxy_set_header Host $host; }
    location /api/ { proxy_pass http://127.0.0.1:8000; proxy_set_header Host $host; }
    location /api/research/stream {            # SSE: no buffering
        proxy_pass http://127.0.0.1:8000;
        proxy_buffering off;
        proxy_read_timeout 300s;
    }
}
```

```bash
sudo certbot --nginx -d rag.example.com
```

> SSE (`/api/research/stream`) requires `proxy_buffering off` — without it the
> live trace arrives all at once instead of streaming.

## Option 2 — Split PaaS deployment (no VPS)

**Backend → Render / Railway / Fly.io**

```bash
# build command:  pip install -r requirements.txt && alembic upgrade head && python -m app.utils.seed
# start command:  uvicorn app.main:app --host 0.0.0.0 --port $PORT
# env:           DATABASE_URL=postgresql+psycopg://… (Render Postgres)
```

**Frontend → Vercel / Netlify**

```bash
cd frontend && npm ci && npm run build     # static output in dist/
# env: BACKEND_URL=https://your-api.onrender.com  (used by the /api proxy)
```

Set `BACKEND_URL` in the frontend build environment — the Vite proxy config
reads it, so no URL is ever hardcoded in browser code.

## Production checklist

- [ ] `OPENAI_API_KEY`, `TAVILY_API_KEY` set as secrets (never in the repo)
- [ ] `DATABASE_URL` → PostgreSQL for multi-instance deployments
- [ ] HTTPS + `proxy_buffering off` for the SSE route
- [ ] `COST_BUDGET_USD`, `MAX_RETRIEVAL_OPS`, `REQUEST_TIMEOUT_S` tuned
- [ ] Structured logs shipped (JSON to stdout — default)
- [ ] Health endpoint monitored: `GET /api/health`
- [ ] Regular `pg_dump` / volume backups (documents, runs, evaluation rows)

## Scaling notes

- The retrieval index is an in-process cache rebuilt automatically when the
  chunk population changes — with multiple uvicorn workers each worker keeps
  its own cache (fine; rebuild is cheap for thousands of chunks).
- For >100k chunks move vectors to pgvector and replace
  `app/retrieval/vector_store.py` internals — the `hybrid_search()` interface
  stays identical.
- Rate limiting (slowapi) is in-process; add a shared store (Redis) if you run
  multiple replicas.
