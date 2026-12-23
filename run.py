#!/usr/bin/env python3
"""Set up and start the assistant on Windows, macOS or Linux:  python run.py

Creates a virtual environment, installs dependencies, downloads the local models if they are missing, and serves the
app at http://localhost:8000. Later starts skip whatever is already done.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND, FRONTEND = ROOT / "backend", ROOT / "frontend"
VENV = BACKEND / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def setting(name: str, default: str) -> str:
    """Read a setting from the environment or .env, as the backend does."""
    if name in os.environ:
        return os.environ[name]
    env = ROOT / ".env"
    for line in env.read_text("utf-8").splitlines() if env.exists() else []:
        key, _, value = line.partition("=")
        if key.strip() == name:
            return value.split(" #")[0].strip().strip("\"'")
    return default


def install_backend() -> None:
    lock = BACKEND / "requirements.lock"
    digest, stamp = hashlib.sha256(lock.read_bytes()).hexdigest(), VENV / ".installed"
    if stamp.exists() and stamp.read_text() == digest:
        return
    print("Installing Python packages (first start only)")
    if not PYTHON.exists():
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
    subprocess.run([str(PYTHON), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", str(lock)], check=True)
    stamp.write_text(digest)


def build_frontend() -> None:
    if (FRONTEND / "dist" / "index.html").exists():
        return
    npm = shutil.which("npm")
    if not npm:
        sys.exit("The web app is not built yet. Install Node.js 20 or newer from https://nodejs.org and start again.")
    print("Building the web app (first start only)")
    subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=FRONTEND, check=True)
    subprocess.run([npm, "run", "build"], cwd=FRONTEND, check=True)


def installed_models(url: str) -> list[str] | None:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"{url}/api/tags", timeout=3) as res:
            return [m["name"] for m in json.load(res)["models"]]
    except (OSError, ValueError):
        return None


def prepare_models() -> None:
    url = setting("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    ollama = shutil.which("ollama")
    models = installed_models(url)
    if models is None and ollama:
        print("Starting Ollama")
        detach = {"creationflags": 0x00000008} if os.name == "nt" else {"start_new_session": True}
        subprocess.Popen([ollama, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detach)
        for _ in range(20):
            time.sleep(1)
            if (models := installed_models(url)) is not None:
                break
    if models is None:
        print("\nOllama is not running. It runs the AI models on this computer.\n"
              "Install it from https://ollama.com/download, then start this script again.\n")
        return
    for name in (setting("EMBEDDING_MODEL", "nomic-embed-text"), setting("LLM_MODEL", "qwen3:4b-instruct")):
        if name in models or f"{name}:latest" in models:
            continue
        if not ollama:
            print(f"Model {name} is missing. Download it on the Settings page.")
            continue
        print(f"Downloading {name} (first start only)")
        if subprocess.run([ollama, "pull", name], env=os.environ | {"OLLAMA_HOST": url}).returncode:
            print(f"Could not download {name}. You can retry on the Settings page.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    parser.add_argument("--no-models", action="store_true", help="do not start Ollama or download models")
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        sys.exit(f"Python 3.11 or newer is required. This is {sys.version.split()[0]}.")
    install_backend()
    build_frontend()
    if not args.no_models:
        prepare_models()
    url = f"http://localhost:{args.port}"
    print(f"\nReady at {url}  (Ctrl+C stops it)\n")
    if not args.no_browser:
        threading.Timer(4, webbrowser.open, [url]).start()
    try:
        subprocess.run([str(PYTHON), "-m", "uvicorn", "app.main:app", "--port", str(args.port), "--no-access-log"],
                       cwd=BACKEND)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f"\nThis step failed: {' '.join(map(str, exc.cmd))}")
