"""Starts the existing backend next to the Streamlit script, and decides what each visitor may see.

Streamlit Community Cloud runs one Python app, so the backend is a local process that listens on 127.0.0.1 only. It
uses the fast engine: small models that answer in seconds on the two shared processor cores there.
"""
import atexit
import base64
import binascii
import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

ROOT = Path(__file__).resolve().parents[2]
HOME = Path(os.environ.get("APP_HOME", Path.home() / ".cache" / "agentic-rag-assistant"))
API_PORT = int(os.environ.get("API_PORT", "8765"))
MAX_FILE_MB, MAX_FILES_EACH, MAX_RUNS_LISTED = 10, 20, 100

# Kept on `sys` because Streamlit reloads this module after an update, while the process keeps running.
if not hasattr(sys, "_rag_processes"):
    sys._rag_processes = []
PROCESSES: list[subprocess.Popen] = sys._rag_processes


def stop_processes() -> None:
    """Stop the backend and wait, so its port is free when it is started again."""
    while PROCESSES:
        process = PROCESSES.pop()
        process.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=10)
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()


atexit.register(stop_processes)


class Services:
    """The running backend, and the files and questions that belong to each visitor."""

    def __init__(self) -> None:
        stop_processes()
        HOME.mkdir(parents=True, exist_ok=True)
        # What belongs to whom is only kept in memory, so files from before a restart have no owner any more.
        shutil.rmtree(HOME / "data", ignore_errors=True)
        print("Starting the research backend", flush=True)
        self.runs: dict[str, list[str]] = {}        # visitor -> own runs, newest first
        self.uploads: dict[str, dict[str, bool]] = {}   # visitor -> document -> may delete it
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{API_PORT}", timeout=60, trust_env=False)
        environment = os.environ | {
            "ENGINE": "fast", "DATA_DIR": str(HOME / "data"), "MODEL_CACHE_DIR": str(HOME / "models"),
            "LLM_NUM_THREAD": "2", "MAX_DOCUMENT_MB": str(MAX_FILE_MB), "RATE_LIMIT_RESEARCH": "120",
            "LOG_LEVEL": "WARNING", "MALLOC_ARENA_MAX": "2", "SHARE_PASSWORD": ""}
        with (HOME / "backend.log").open("wb") as output:
            self.backend = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(API_PORT),
                 "--no-access-log"], cwd=ROOT / "backend", env=environment, stdout=output, stderr=subprocess.STDOUT,
                start_new_session=True)
        PROCESSES.append(self.backend)
        self._wait_for(lambda: self.http.get("/api/health").json()["models_ready"], 300)
        print("Reading the sample files", flush=True)
        samples = self.http.post("/api/documents/samples").raise_for_status().json()
        self.samples = {d["id"] for d in samples}
        self._wait_for(lambda: all(d["status"] in ("indexed", "failed") for d in self.http.get("/api/documents").json()
                                   if d["id"] in self.samples), 300)
        print("Ready", flush=True)

    def _wait_for(self, ready, seconds: int) -> None:
        for _ in range(seconds * 2):
            if not self.alive():
                break
            with contextlib.suppress(httpx.HTTPError):
                if ready():
                    return
            time.sleep(0.5)
        tail = (HOME / "backend.log").read_text(errors="replace")[-800:]
        raise RuntimeError(f"The research backend did not start. End of its log:\n{tail}")

    def alive(self) -> bool:
        return self.backend.poll() is None


def _reply(status: int, body: str = "", kind: str = "application/json") -> dict:
    return {"status": status, "body": body, "type": kind}


def _refuse(status: int, detail: str) -> dict:
    return _reply(status, httpx.Response(status, json={"detail": detail}).text)


class Gateway:
    """Passes requests of one visitor on to the backend.

    There are no accounts, so a random number kept in the visitor's browser says whose files and questions are whose.
    Only the calls below exist here. Everything else in the backend stays out of reach from the internet.
    """

    def __init__(self, services: Services, visitor: str) -> None:
        self.services, self.http = services, services.http
        self.runs = services.runs.setdefault(visitor, [])
        self.uploads = services.uploads.setdefault(visitor, {})

    def _documents(self) -> list[dict]:
        allowed = self.services.samples | set(self.uploads)
        return [d for d in self.http.get("/api/documents").json() if d["id"] in allowed]

    def _tables(self) -> list[str]:
        return [t["table_name"] for d in self._documents() for t in d["datasets"]]

    def _pass(self, method: str, path: str, **kwargs) -> dict:
        response = self.http.request(method, path, **kwargs)
        return _reply(response.status_code, response.text, response.headers.get("content-type", "application/json"))

    def handle(self, request: dict) -> dict:
        try:
            method, url = str(request["method"]), urlsplit(str(request["path"]))
            return self._route(method, url.path, parse_qs(url.query), request)
        except (KeyError, TypeError, ValueError):
            return _refuse(400, "The request could not be read.")
        except httpx.HTTPError:
            return _refuse(503, "The research backend is restarting. Try again in a minute.")

    def _route(self, method: str, path: str, query: dict, request: dict) -> dict:
        call = (method, path)
        ids = self.runs[:MAX_RUNS_LISTED] or ["none"]
        if call == ("GET", "/api/system"):
            return self._pass("GET", path)
        if call == ("GET", "/api/analytics/overview"):
            return self._pass("GET", path, params={"ids": ids})
        if call == ("GET", "/api/analytics/comparison"):
            return _reply(200, '{"evaluation_id": null, "systems": {}}')
        if call == ("GET", "/api/evaluate/results"):
            return _reply(200, '{"evaluation": null, "results": []}')
        if call == ("GET", "/api/documents"):
            return _reply(200, httpx.Response(200, json=self._documents()).text)
        if call == ("GET", "/api/datasets"):
            tables = set(self._tables())
            return _reply(200, httpx.Response(200, json=[t for t in self.http.get(path).json()
                                                         if t["table_name"] in tables]).text)
        if call == ("POST", "/api/documents/upload"):
            return self._upload(request["file"])
        if call == ("GET", "/api/research"):
            return self._pass("GET", path, params={"ids": ids, "q": query.get("q", [""])[0],
                                                   "offset": query.get("offset", ["0"])[0], "limit": 50})
        if call == ("POST", "/api/research"):
            return self._start(httpx.Response(200, text=request["body"]).json())
        if method == "GET" and (m := re.fullmatch(r"/api/datasets/([a-z0-9_]+)/preview", path)):
            return self._pass("GET", path) if m[1] in self._tables() else _refuse(404, "Dataset not found.")
        if m := re.fullmatch(r"/api/documents/([\w-]+)", path):
            return self._document(method, path, m[1])
        if m := re.fullmatch(r"/api/research/([\w-]+)(/cancel|/resume|/export)?", path):
            if m[1] not in self.runs:
                return _refuse(404, "Research run not found.")
            if (method, m[2]) in (("GET", None), ("GET", "/export"), ("POST", "/cancel"), ("POST", "/resume")):
                return self._pass(method, path)
            if (method, m[2]) == ("DELETE", None):
                reply = self._pass(method, path)
                if reply["status"] == 204:
                    self.runs.remove(m[1])
                return reply
        return _refuse(403, "This is not available in the public demo.")

    def _start(self, asked: dict) -> dict:
        """Limit the search to the sample files and this visitor's own uploads."""
        documents = {d["id"] for d in self._documents()}
        options = asked.get("options") or {}
        tables = self._tables()
        chosen, sheets = options.get("document_ids"), options.get("datasets")
        # The backend reads an empty list as "all files", which would include those of other visitors.
        options |= {"document_ids": sorted(documents if chosen is None else documents & set(chosen)) or ["none"],
                    "datasets": tables if sheets is None else [t for t in tables if t in sheets], "model": None}
        body = {"question": asked["question"], "options": options}
        if session := asked.get("session_id"):
            own = {r["session_id"] for r in self.http.get("/api/research", params={
                "ids": self.runs[:MAX_RUNS_LISTED] or ["none"], "limit": MAX_RUNS_LISTED}).json()}
            if session not in own:
                return _refuse(404, "That research session no longer exists.")
            body["session_id"] = session
        response = self.http.post("/api/research", json=body)
        if response.status_code == 202:
            self.runs.insert(0, response.json()["run_id"])
        return _reply(response.status_code, response.text)

    def _upload(self, file: dict) -> dict:
        if len(self.uploads) >= MAX_FILES_EACH:
            return _refuse(409, f"The demo keeps up to {MAX_FILES_EACH} files for each visitor. Delete one first.")
        if len(file["data"]) > MAX_FILE_MB * 1024 * 1024 * 4 / 3 + 4:
            return _refuse(413, f"The file is larger than the {MAX_FILE_MB} MB limit.")
        try:
            data = base64.b64decode(file["data"], validate=True)
        except binascii.Error:
            return _refuse(400, "The file did not arrive complete. Try again.")
        response = self.http.post("/api/documents/upload", files={"file": (str(file["name"]), data)})
        if response.status_code == 202:
            document = response.json()
            # A duplicate may belong to someone else, so it can be searched here but not deleted.
            self.uploads.setdefault(document["id"], not document["duplicate"])
        return _reply(response.status_code, response.text)

    def _document(self, method: str, path: str, document_id: str) -> dict:
        if document_id not in self.services.samples | set(self.uploads):
            return _refuse(404, "Document not found.")
        if method == "GET":
            return self._pass("GET", path)
        if method != "DELETE":
            return _refuse(403, "This is not available in the public demo.")
        if document_id in self.services.samples:
            return _refuse(403, "The sample files are shared by all visitors and stay here.")
        if self.uploads[document_id]:
            reply = self._pass("DELETE", path)
            if reply["status"] not in (204, 404):
                return reply
        del self.uploads[document_id]
        return _reply(204)
