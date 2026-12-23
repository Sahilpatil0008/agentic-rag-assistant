# Hugging Face Space: web app, API, Ollama and the trained models in one container.
# deploy.py uploads this file as the Dockerfile at the root of the Space.
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM ollama/ollama:0.40.25 AS ollama

FROM python:3.12-slim
RUN useradd --uid 1000 --create-home app && mkdir -p /data /srv/models && chown app /data /srv/models
COPY --from=ollama /usr/bin/ollama /usr/bin/ollama
COPY --from=ollama /usr/lib/ollama /usr/lib/ollama
WORKDIR /srv/backend
COPY backend/requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock

USER app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/data MODEL_CACHE_DIR=/srv/models/reranker \
    OLLAMA_MODELS=/srv/models/ollama OLLAMA_HOST=127.0.0.1:11434 \
    OLLAMA_KEEP_ALIVE=-1 OLLAMA_NUM_PARALLEL=1 OLLAMA_FLASH_ATTENTION=1 \
    LLM_MODEL=qwen3:4b-instruct EMBEDDING_MODEL=nomic-embed-text
# The models are part of the image, so a Space that wakes up does not download them again.
RUN ollama serve & \
    until ollama list >/dev/null 2>&1; do sleep 1; done; \
    ollama pull "$LLM_MODEL" && ollama pull "$EMBEDDING_MODEL" && \
    ls "$OLLAMA_MODELS"/blobs/sha256-* >/dev/null  # stop the build if the models are not in this image

COPY --chown=app backend/ ./
RUN python -c "from app.retrieval.reranker import reranker as r; r.start(); r.wait(); assert r.status == 'ready', r.status"
COPY --chown=app sample_data /srv/sample_data
COPY --chown=app evaluation /srv/evaluation
COPY --chown=app --from=web /web/dist /srv/frontend/dist
COPY --chown=app deploy/huggingface/start.sh /srv/start.sh
EXPOSE 7860
CMD ["bash", "/srv/start.sh"]
