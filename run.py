#!/usr/bin/env python3
"""Set up and start the assistant on Windows, macOS or Linux:  python run.py

Creates a virtual environment, installs dependencies, downloads the local models if they are missing, and serves the
app at http://localhost:8000. Later starts skip whatever is already done. Add --share for a public link with a password.
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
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
    built, stamp = (FRONTEND / "dist" / "index.html").exists(), FRONTEND / "dist" / ".built"
    sources = [FRONTEND / "index.html", FRONTEND / "package-lock.json", *(FRONTEND / "src").rglob("*")]
    digest = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(sources) if p.is_file())).hexdigest()
    if built and stamp.exists() and stamp.read_text() == digest:
        return
    npm = shutil.which("npm")
    if built and not npm:
        return
    if not npm:
        sys.exit("The web app is not built yet. Install Node.js 20 or newer from https://nodejs.org and start again.")
    print("Building the web app (first start and after updates)")
    subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=FRONTEND, check=True)
    subprocess.run([npm, "run", "build"], cwd=FRONTEND, check=True)
    stamp.write_text(digest)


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


def port_in_use(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def wait_until_up(port: int, server: subprocess.Popen, protected: bool) -> bool:
    """Wait for the app. With `protected`, succeed only if it refuses a request that has no password."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(120):
        if server.poll() is not None:
            return False
        try:
            opener.open(f"http://127.0.0.1:{port}/api/health", timeout=3)
            return not protected
        except urllib.error.HTTPError as exc:
            return exc.code == 401
        except OSError:
            time.sleep(0.5)
    return False


def open_tunnel(cloudflared: str, port: int) -> tuple[subprocess.Popen, str]:
    """Start a free Cloudflare quick tunnel and return it with its public address."""
    tunnel = subprocess.Popen([cloudflared, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                              errors="replace")
    address: list[str] = []
    lines: list[str] = []
    done = threading.Event()

    def read() -> None:
        # Keep reading after the address is found, or cloudflared stops once its output buffer is full.
        for line in tunnel.stdout:
            if not address:
                lines.append(line)
                if found := re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", line):
                    address.append(found[0])
                    done.set()
        done.set()

    threading.Thread(target=read, daemon=True).start()
    done.wait(60)
    if not address:
        tunnel.terminate()
        sys.exit("Cloudflare did not give a public address. Its last messages:\n" + "".join(lines[-8:]))
    return tunnel, address[0]


def share_settings() -> tuple[str, str]:
    """Find cloudflared and choose the password. Stops with instructions if something is missing."""
    cloudflared = shutil.which("cloudflared")
    if not cloudflared:
        how = {"win32": "winget install --id Cloudflare.cloudflared", "darwin": "brew install cloudflared"}.get(
            sys.platform, "see https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/")
        sys.exit(f"Sharing needs the free program cloudflared. Install it, open a new terminal and start again:\n  {how}")
    password = setting("SHARE_PASSWORD", "") or secrets.token_urlsafe(12)
    if len(password) < 12:
        sys.exit("SHARE_PASSWORD must have at least 12 characters, because the link is reachable from the internet.")
    return cloudflared, password


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    parser.add_argument("--no-models", action="store_true", help="do not start Ollama or download models")
    parser.add_argument("--share", action="store_true",
                        help="also create a temporary public link, protected by a password (needs cloudflared)")
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        sys.exit(f"Python 3.11 or newer is required. This is {sys.version.split()[0]}.")
    if port_in_use(args.port):
        sys.exit(f"Port {args.port} is already in use, perhaps by this app in another window. Stop that one first, or "
                 "choose another port with --port 8010.")
    cloudflared, password = share_settings() if args.share else ("", setting("SHARE_PASSWORD", ""))
    install_backend()
    build_frontend()
    if not args.no_models:
        prepare_models()
    env = os.environ | {"SHARE_PASSWORD": password}
    if args.share:
        env["LOG_LEVEL"] = setting("LOG_LEVEL", "WARNING")  # keep the link and password in view
        env["ALLOWED_HOSTS"] = setting("ALLOWED_HOSTS", "localhost,127.0.0.1") + ",*.trycloudflare.com"
    url = f"http://localhost:{args.port}"
    server = tunnel = None
    try:
        server = subprocess.Popen([str(PYTHON), "-m", "uvicorn", "app.main:app", "--port", str(args.port),
                                   "--no-access-log"], cwd=BACKEND, env=env)
        if not wait_until_up(args.port, server, bool(password)):
            sys.exit("The app did not start. The messages above say why.")
        if args.share:
            print("Creating the public link")
            tunnel, public = open_tunnel(cloudflared, args.port)
            print(f"\nShare this link:  {public}\nUser name:        guest\nPassword:         {password}\n\n"
                  "Anyone with both can read, add and delete your files here, so give them only to people you trust.\n"
                  "The link works while this window is open and the computer is awake, and changes at every start.")
        print(f"\nReady at {url}  (Ctrl+C stops it)\n")
        if not args.no_browser:
            webbrowser.open(url)
        server.wait()
    except KeyboardInterrupt:
        pass
    finally:
        for process in (tunnel, server):
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f"\nThis step failed: {' '.join(map(str, exc.cmd))}")
