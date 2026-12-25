# Deployment

## On your own computer

`python run.py` needs Python 3.11+, Ollama, and Node.js 20+ if the web app is not built yet. Data is kept in
`backend/data`. Options: `--port 9000`, `--no-browser`, `--no-models`.

## Docker Compose

```bash
docker compose up --build -d
```

| Service | Role |
| --- | --- |
| `app` | API and web app on <http://localhost:8000> |
| `db` | PostgreSQL 17 with pgvector |
| `ollama` | Runs the models |
| `models` | Downloads the models once, then exits |
| `searxng` | Optional private web search |

Follow the model download with:

```bash
docker compose logs -f models
```

On macOS, Docker cannot use the GPU. `python run.py` with the native Ollama app is much faster there.

### NVIDIA GPU

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build -d
```

### Private web search

Put `SEARXNG_URL=http://searxng:8080` in `.env`, then:

```bash
docker compose --profile search up --build -d
```

## Streamlit Community Cloud

> **Demo only: do not rely on its answers.** The free plan has too little memory for the normal model. The compressed one
> used here fully answered 3 of 6 test questions, gave wrong answers to 2 of them, and took almost 5 minutes per question
> on 2 CPU cores. The normal model scored 95.8% on all 36 questions.

Free, and needs neither a token nor an API key. `deploy/streamlit` is a small web page that starts Ollama and the same
backend on Streamlit's server.

1. Sign in at <https://share.streamlit.io> with GitHub and choose **Create app**, then deploy from GitHub.
2. Set the repository to your copy of this project, the branch to `main` and the main file to `deploy/streamlit/app.py`.
3. Under **Advanced settings**, choose Python 3.12. Leave the secrets empty. Then choose **Deploy**.

Each `git push` to `main` updates the app. The first visit after a restart downloads about 1.8 GB of models.

Streamlit limits an app to about 2.7 GB of memory and 2 CPU cores, so this version uses `Qwen3-4B-Instruct` compressed to
1.6 GB, a shorter context and no reranker. Visitors see only their own uploads and questions on the
page, but there is no login, and everything is erased when the app restarts. Do not upload confidential files.

To try the page on your own computer:

```bash
pip install -r deploy/streamlit/requirements.txt
```

```bash
streamlit run deploy/streamlit/app.py
```

## Hugging Face Space

**Without a token, in the browser.** Put the contents of `deploy/huggingface/Dockerfile.from-github` in a file named
`Dockerfile` in any Docker Space and commit. The Space downloads this repository from GitHub and builds itself. To update it
later, choose Factory rebuild in the Space settings. Forks must change the GitHub address in that file.

**With a token.** `deploy/huggingface` builds one container with the app, Ollama and the models. You need a Hugging Face PRO plan (Docker
Spaces require one) and an access token with write permission. The token is used only to upload; the app needs none.

```bash
pip install huggingface_hub
hf auth login
python deploy/huggingface/deploy.py
```

Or deploy from GitHub, without Python on your computer: save the token as a repository secret named `HF_TOKEN` (Settings >
Secrets and variables > Actions), then open Actions > Deploy to Hugging Face > Run workflow.

The Space is private unless you add `--public`. There is no login, so everyone who can open it shares the same files and
history. Its storage is erased on restart, and the sample files are loaded again each time. The default hardware has 2 CPU
cores, so answers can take several minutes; choose a GPU in the Space settings for normal use.

## Settings

Copy `.env.example` to `.env`. Every setting is optional and none is an API key. Set `POSTGRES_PASSWORD` before the first
start if other people can reach the machine.

Changing `EMBEDDING_MODEL` or `EMBEDDING_DIM` makes stored embeddings unusable. Start with an empty database and upload
the files again.

## Sharing it with other people

The app has no accounts. Anyone who can open it can read, add and delete every file and run.

### Public link from your own computer

Install `cloudflared` once: `winget install --id Cloudflare.cloudflared` on Windows, `brew install cloudflared` on macOS, or
[a package for Linux](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/). No account is
needed. Then, in a new terminal:

```bash
python run.py --share
```

It prints a public address and a password. Keep the window open and the computer awake. To stop sharing, press Ctrl+C.

- The address changes at every start. Set `SHARE_PASSWORD` in `.env` (12 characters or more) to keep the same password.
- Traffic passes through Cloudflare, which decrypts it on the way. Cloudflare offers these links for testing, without an
  uptime guarantee.
- The free link holds back live events, so progress appears every few seconds and the answer arrives in one piece.
- One question runs at a time. Others wait in line.
- Model downloads are switched off while the app is shared.
- If no address appears, look for a `config.yml` or `config.yaml` in the `.cloudflared` folder of your user account.
  Cloudflare does not allow these links while it exists.

### Your own server

1. Keep the port bound to `127.0.0.1`.
2. Put a reverse proxy with TLS and sign-in in front, such as Caddy or nginx with oauth2-proxy.
3. Set `ALLOWED_HOSTS` to the public host name, and let the proxy pass the original `Host` header.
4. Turn off response buffering for `/api/`, or live steps arrive all at once (`proxy_buffering off;` in nginx).

## Backup

Local install: stop the app and copy `backend/data`. Docker: back up the `db-data` and `app-data` volumes together,
because uploaded tables are in `app-data` and everything else is in `db-data`.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| "Cannot use Ollama" | Start Ollama. In Docker, check `docker compose logs ollama`. |
| "Missing local model(s)" | Download it under Settings, or run the `ollama pull` command in the message |
| Very slow answers | Lower "Passages per search" in Settings, or use a GPU |
| Reranker "unavailable" | The one-time download from Hugging Face failed. Search still works with fused scores. |
| "Invalid host header" | Add the host name you use to `ALLOWED_HOSTS` |
| "No text found" | The PDF is a scan. Run OCR first, for example with OCRmyPDF. |
