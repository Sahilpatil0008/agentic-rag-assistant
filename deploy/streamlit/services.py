"""Starts what the Streamlit page needs on the same machine: Ollama with the models, and the existing backend.

Streamlit Community Cloud runs one Python app and has no Docker, so both are started as local processes. They listen on
127.0.0.1 only. A compressed model is used because an app there gets at most about 2.7 GB of memory.
"""
import atexit
import contextlib
import hashlib
import io
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
HOME = Path(os.environ.get("APP_HOME", Path.home() / ".cache" / "agentic-rag-assistant"))
# CPU-only build of Ollama by conda-forge: 26 MB, where the official archive is 1.7 GB because of its GPU libraries.
OLLAMA_URL = "https://conda.anaconda.org/conda-forge/linux-64/ollama-0.40.25-cpu_h3b4c4e6_0.conda"
OLLAMA_SHA256 = "3c4a2bef8b1e584113787eb217dac6a185e558d0ee8e2f40f3bb2b8fdb73bcab"
OLLAMA_PORT, API_PORT = 11435, 8765
API = f"http://127.0.0.1:{API_PORT}"
OLLAMA = f"http://127.0.0.1:{OLLAMA_PORT}"
# Qwen3 4B Instruct, compressed to 1.6 GB. Smaller models gave wrong answers to questions with several parts.
LLM = os.environ.get("LLM_MODEL", "huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF:Q2_K")
# The 8-bit version of nomic-embed-text needs half the memory.
EMBEDDER = os.environ.get("EMBEDDING_MODEL", "huggingface.co/nomic-ai/nomic-embed-text-v1.5-GGUF:Q8_0")


# Kept on `sys` because Streamlit reloads this module after an update, while the processes keep running.
if not hasattr(sys, "_rag_processes"):
    sys._rag_processes = []
PROCESSES: list[subprocess.Popen] = sys._rag_processes


def stop_processes() -> None:
    """Stop both services and wait, so their ports are free when they are started again."""
    while PROCESSES:
        process = PROCESSES.pop()
        process.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=10)
        # Ollama's model processes outlive it when it crashes, and would keep their memory.
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()


atexit.register(stop_processes)


def log(text: str) -> None:
    """Shown in the app's log on Streamlit Community Cloud."""
    print(text, flush=True)


def _install_ollama() -> str:
    """Return the path of an Ollama program, downloading a pinned and verified build when there is none."""
    if found := shutil.which("ollama"):
        return found
    target = HOME / "ollama" / "bin" / "ollama"
    if target.exists():
        return str(target)
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise RuntimeError("Install Ollama from https://ollama.com, then start this page again.")
    import zstandard

    data = httpx.get(OLLAMA_URL, follow_redirects=True, timeout=120).raise_for_status().content
    if hashlib.sha256(data).hexdigest() != OLLAMA_SHA256:
        raise RuntimeError("The Ollama download does not match its checksum, so it was not used.")
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        name = next(n for n in package.namelist() if n.startswith("pkg-"))
        stream = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(package.read(name)))
    staging = HOME / "ollama.partial"
    shutil.rmtree(staging, ignore_errors=True)
    with tarfile.open(fileobj=stream, mode="r|") as archive:
        archive.extractall(staging, filter="data")
    shutil.rmtree(HOME / "ollama", ignore_errors=True)
    staging.rename(HOME / "ollama")
    return str(target)


def _start(command: list[str], log: str, cwd: Path, **env: str) -> subprocess.Popen:
    with (HOME / log).open("ab") as output:
        process = subprocess.Popen(command, cwd=cwd, env=os.environ | env, stdout=output, stderr=subprocess.STDOUT,
                                   start_new_session=True)
    PROCESSES.append(process)
    return process


def _wait(url: str, process: subprocess.Popen, log: str, seconds: int = 90) -> None:
    for _ in range(seconds * 2):
        if process.poll() is not None:
            break
        try:
            if httpx.get(url, timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    tail = (HOME / log).read_text(errors="replace")[-600:]
    raise RuntimeError(f"A local service did not start. End of {log}:\n{tail}")


def _pull(model: str) -> None:
    with httpx.stream("POST", f"{OLLAMA}/api/pull", json={"model": model}, timeout=300) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            event = json.loads(line) if line else {}
            if "error" in event:
                raise RuntimeError(f"Could not download {model}: {event['error']}")


class Services:
    """The running processes, and the ids of the sample files that every visitor may search."""

    def __init__(self) -> None:
        stop_processes()
        HOME.mkdir(parents=True, exist_ok=True)
        log("Preparing Ollama")
        program = _install_ollama()
        self.ollama = _start([program, "serve"], "ollama.log", HOME, OLLAMA_HOST=f"127.0.0.1:{OLLAMA_PORT}",
                             OLLAMA_MODELS=str(HOME / "models"), OLLAMA_NUM_PARALLEL="1",
                             OLLAMA_FLASH_ATTENTION="1", OLLAMA_KV_CACHE_TYPE="q8_0",
                             # Without this the model server keeps up to 8 GB of old prompts in memory.
                             LLAMA_ARG_CACHE_RAM="0",
                             # Do not keep a second, rearranged copy of the model: 300 MB for little extra speed.
                             LLAMA_ARG_REPACK="0", MALLOC_ARENA_MAX="2")
        _wait(f"{OLLAMA}/api/version", self.ollama, "ollama.log")
        for model in (EMBEDDER, LLM):
            log(f"Downloading {model}")
            _pull(model)
        log("Starting the research backend")
        self.backend = _start([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port",
                               str(API_PORT), "--no-access-log"], "backend.log", ROOT / "backend",
                              DATA_DIR=str(HOME / "data"), OLLAMA_BASE_URL=OLLAMA, LLM_MODEL=LLM,
                              EMBEDDING_MODEL=EMBEDDER, LLM_NUM_CTX=os.environ.get("LLM_NUM_CTX", "3072"),
                              RERANKER_ENABLED=os.environ.get("RERANKER_ENABLED", "false"),
                              LLM_NUM_THREAD=os.environ.get("LLM_NUM_THREAD", "2"), MALLOC_ARENA_MAX="2",
                              MAX_DOCUMENT_MB="10", RATE_LIMIT_RESEARCH="30")
        _wait(f"{API}/api/health", self.backend, "backend.log")
        log("Reading the sample files")
        samples = httpx.post(f"{API}/api/documents/samples", timeout=60).raise_for_status().json()
        self.sample_ids = {d["id"] for d in samples}
        for _ in range(300):
            if all(d["status"] in ("indexed", "failed") for d in httpx.get(f"{API}/api/documents", timeout=30).json()):
                break
            time.sleep(1)

    def alive(self) -> bool:
        return self.ollama.poll() is None and self.backend.poll() is None
