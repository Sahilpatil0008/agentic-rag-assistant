#!/usr/bin/env bash
# Starts Ollama, then the app. If either stops, the container stops and the Space shows the error.
set -euo pipefail

# Hugging Face's proxy decides which host names reach this container, so the host check is off here.
# Changes are still accepted only from the Space's own address.
export ALLOWED_HOSTS="${ALLOWED_HOSTS:-*}"
if [ -n "${SPACE_HOST:-}" ]; then export CORS_ORIGINS="https://${SPACE_HOST}"; fi

# The container sees every core of the host but may use only CPU_CORES. More threads than that are much slower.
if [ -n "${CPU_CORES:-}" ]; then export LLM_NUM_THREAD="${LLM_NUM_THREAD:-${CPU_CORES%%.*}}"; fi

ollama serve &
uvicorn app.main:app --host 0.0.0.0 --port 7860 --workers 1 &

# Space storage is empty after a restart, so load the sample files. Files already stored are skipped.
if [ "${LOAD_SAMPLES:-true}" = "true" ]; then
  python - <<'PY' || echo "Sample files were not loaded. Use the button on the Knowledge base page."
import time
import urllib.request

for _ in range(60):
    try:
        urllib.request.urlopen("http://127.0.0.1:11434/api/version", timeout=2)
        urllib.request.urlopen("http://127.0.0.1:7860/api/health", timeout=5)
        break
    except OSError:
        time.sleep(1)
request = urllib.request.Request("http://127.0.0.1:7860/api/documents/samples", method="POST")
urllib.request.urlopen(request, timeout=60)
PY
fi
wait -n
exit 1
