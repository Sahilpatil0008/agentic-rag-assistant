"""Shared fixtures. The app runs for real; only the Ollama HTTP server is replaced by a scripted one."""
import json
import os
import re
import tempfile
from pathlib import Path

os.environ.update(DATA_DIR=tempfile.mkdtemp(prefix="rag-test-"), RERANKER_ENABLED="false", LOG_LEVEL="ERROR",
                  RATE_LIMIT_RESEARCH="1000", RATE_LIMIT_UPLOAD="1000", SEARXNG_URL="")
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "")

import httpx  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.retrieval.nlp import content_tokens  # noqa: E402
from app.services.llm import ollama  # noqa: E402


class FakeOllama:
    """Answers the Ollama API. Tests replace entries of `on` (schema title -> function of the prompt)."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.models = [settings.llm_model, f"{settings.embedding_model}:latest"]
        self.on = {
            "Classification": lambda p: {"analysis": "one lookup", "multi_hop": False, "source": "documents"},
            "ResolvedQuestion": lambda p: {"question": re.search(r"Next question: (.*)", p)[1]},
            "Judgement": lambda p: {"found": "the answer", "missing": "", "sufficient": True},
            "RewrittenQuery": lambda p: {"query": "different words", "source": "documents"},
            "SqlQuery": lambda p: {"sql": "SELECT COUNT(*) AS total FROM customers"},
            "Verdicts": self.accept_all,
            "text": lambda p: "Furniture can be returned within 30 days [1].",
        }

    @staticmethod
    def accept_all(prompt: str) -> dict:
        claims = re.findall(r"^(\d+)\. .*\(cites ([\d, ]+|nothing)\)$", prompt, re.M)
        return {"contradiction": "", "verdicts": [
            {"claim": int(n), "evidence": [int(x) for x in re.findall(r"\d+", ids)] or [1], "supported": True}
            for n, ids in claims]}

    def count(self, title: str) -> int:
        return sum(t == title for t, _ in self.calls)

    @staticmethod
    def embedding(text: str) -> list[float]:
        words = np.zeros(settings.embedding_dim)
        for token in content_tokens(re.sub(r"^search_\w+: ", "", text)):
            words[1 + sum(ord(c) * 31 ** i for i, c in enumerate(token)) % (settings.embedding_dim - 1)] += 1
        words = words / (np.linalg.norm(words) or 1) * np.sqrt(0.5)
        words[0] = np.sqrt(0.5)  # real embedding models also give unrelated texts a similarity near 0.5
        return words.tolist()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": m, "size": 1} for m in self.models]})
        body = json.loads(request.content)
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [self.embedding(t) for t in body["input"]]})
        prompt = body["messages"][-1]["content"]
        title = body.get("format", {}).get("title", "text")
        self.calls.append((title, prompt))
        out = self.on[title](prompt)
        text = out if isinstance(out, str) else json.dumps(out)
        lines = [{"message": {"content": t}} for t in re.findall(r"\S+\s*|\s+", text)]
        lines.append({"done": True, "done_reason": "stop", "prompt_eval_count": len(prompt) // 4,
                      "eval_count": len(text) // 4})
        return httpx.Response(200, text="\n".join(json.dumps(x) for x in lines))


_fake = FakeOllama()


@pytest.fixture
def llm() -> FakeOllama:
    _fake.reset()
    return _fake


@pytest.fixture(scope="session")
async def client():
    ollama._transport = httpx.MockTransport(_fake)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://localhost") as c:
            yield c


@pytest.fixture(scope="session")
async def samples(client):
    """The bundled sample files, indexed through the real pipeline. Background tasks finish before the response."""
    _fake.reset()
    res = await client.post("/api/documents/samples")
    assert res.status_code == 202, res.text
    docs = (await client.get("/api/documents")).json()
    assert {d["status"] for d in docs} == {"indexed"}, docs
    return {d["filename"]: d for d in docs}


@pytest.fixture
def ask(client, samples, llm):
    """Run one question to completion through the HTTP API and return the stored run."""

    async def _ask(question: str = "What is the return period for furniture?", system: str = "agentic", **options):
        session = options.pop("session_id", None)
        res = await client.post("/api/research", json={"question": question, "system": system, "options": options,
                                                       "session_id": session})
        assert res.status_code == 202, res.text
        run_id = res.json()["run_id"]
        await client.get(f"/api/research/{run_id}/stream")  # returns when the run ends
        return (await client.get(f"/api/research/{run_id}")).json()

    return _ask


SAMPLES = Path(__file__).resolve().parents[2] / "sample_data"
