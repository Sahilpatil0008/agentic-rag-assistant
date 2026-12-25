"""The public Streamlit demo has no accounts, so its gateway must keep visitors apart."""
import base64
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

PATH = Path(__file__).resolve().parents[2] / "deploy" / "streamlit" / "services.py"
spec = importlib.util.spec_from_file_location("streamlit_services", PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.fixture
def demo():
    """A stand-in backend that knows no visitors, like the real one."""
    state = SimpleNamespace(documents={"sample": "handbook.docx"}, runs={}, seen=[])

    def backend(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        state.seen.append(request)
        if path == "/api/documents":
            return httpx.Response(200, json=[{"id": i, "filename": n, "datasets": [{"table_name": f"t_{i}"}]}
                                             for i, n in state.documents.items()])
        if path == "/api/documents/upload":
            document = f"doc{len(state.documents)}"
            state.documents[document] = "private.csv"
            return httpx.Response(202, json={"id": document, "duplicate": False})
        if path == "/api/research" and request.method == "POST":
            run = f"run{len(state.runs)}"
            state.runs[run] = json.loads(request.content)
            return httpx.Response(202, json={"run_id": run})
        if path == "/api/research":
            ids = request.url.params.get_list("ids")
            return httpx.Response(200, json=[{"id": r, "session_id": f"session-{r}"} for r in state.runs if r in ids])
        return httpx.Response(204 if request.method == "DELETE" else 200, json=None if request.method == "DELETE" else {})

    state.services = SimpleNamespace(samples={"sample"}, runs={}, uploads={},
                                     http=httpx.Client(transport=httpx.MockTransport(backend), base_url="http://demo"))
    return state


def visitor(demo, name):
    gateway = module.Gateway(demo.services, name)

    def call(method, path, body=None, file=None):
        reply = gateway.handle({"method": method, "path": path, "body": json.dumps(body), "file": file})
        return reply["status"], json.loads(reply["body"]) if reply["body"] else None
    return call


FILE = {"name": "private.csv", "data": base64.b64encode(b"a,b\n1,2").decode()}


def test_visitors_cannot_reach_each_other(demo):
    a, b = visitor(demo, "a"), visitor(demo, "b")
    _, document = a("POST", "/api/documents/upload", file=FILE)
    _, run = a("POST", "/api/research", {"question": "What is in my file?"})
    own, other = document["id"], run["run_id"]
    assert len(a("GET", "/api/documents")[1]) == 2 and len(b("GET", "/api/documents")[1]) == 1
    assert len(a("GET", "/api/research")[1]) == 1 and b("GET", "/api/research")[1] == []
    for method, path in (("GET", f"/api/documents/{own}"), ("DELETE", f"/api/documents/{own}"),
                         ("GET", f"/api/datasets/t_{own}/preview"), ("GET", f"/api/research/{other}"),
                         ("GET", f"/api/research/{other}/export"), ("DELETE", f"/api/research/{other}"),
                         ("POST", f"/api/research/{other}/cancel")):
        assert b(method, path)[0] == 404, path
    assert b("POST", "/api/research", {"question": "And then?", "session_id": f"session-{other}"})[0] == 404


@pytest.mark.parametrize("chosen", [None, [], ["doc1"], ["doc1", "sample"]])
def test_a_search_never_includes_files_of_other_visitors(demo, chosen):
    visitor(demo, "a")("POST", "/api/documents/upload", file=FILE)
    visitor(demo, "b")("POST", "/api/research", {"question": "What is private?", "options": {
        "sources": ["documents"], "document_ids": chosen, "datasets": ["t_doc1"] if chosen else None}})
    options = list(demo.runs.values())[-1]["options"]
    assert options["document_ids"] and "doc1" not in options["document_ids"]  # an empty list would mean all files
    assert "t_doc1" not in options["datasets"]


def test_only_listed_calls_exist(demo):
    call = visitor(demo, "a")
    for method, path in (("POST", "/api/system/models/pull"), ("POST", "/api/evaluate"), ("GET", "/docs"),
                         ("GET", "/api/research/../documents"), ("POST", "/api/documents/samples"),
                         ("GET", "http://example.com/api/other"), ("DELETE", "/api/documents/sample")):
        assert call(method, path)[0] in (403, 404), path
    assert call("POST", "/api/documents/upload", file={"name": "x.txt", "data": "?"})[0] == 400
    assert module.Gateway(demo.services, "a").handle({"path": 5})["status"] == 400
