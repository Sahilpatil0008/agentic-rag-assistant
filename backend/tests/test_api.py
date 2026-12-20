"""API integration tests (health + document upload + research)."""
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_upload_and_research(tmp_path):
    # Upload a small document
    files = {"file": ("test_doc.txt", b"LangGraph is a framework for stateful multi-step AI applications. "
                                      b"Each node performs one step and edges define control flow. " * 5, "text/plain")}
    r = client.post("/api/documents/upload", files=files)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "indexed"

    # Research over it
    r = client.post("/api/research", json={"question": "What is LangGraph?", "sources": ["documents"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["run_id"]
    assert len(body["trace"]) >= 3
    assert body["answer"]

    # Trace endpoint
    r = client.get(f"/api/research/{body['run_id']}/trace")
    assert r.status_code == 200
    assert len(r.json()["trace"]) >= 3
