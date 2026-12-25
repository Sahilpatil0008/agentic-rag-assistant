"""End-to-end tests over HTTP: the real API, graph, retrieval, SQL and database, with a scripted model."""
import asyncio
import io
import json

import pytest

from app.core.config import settings
from app.services.runs import manager


def nodes(run: dict) -> list[str]:
    return [s["node"] for s in run["trace"]]


async def test_health_and_system(client, llm):
    assert (await client.get("/api/health")).json()["status"] == "ok"
    info = (await client.get("/api/system")).json()
    assert info["models"]["ready"] and info["limits"]["max_retries"] == 2
    llm.models = []
    assert (await client.get("/api/health")).json()["status"] == "degraded"


# ----- acceptance scenarios -----

async def test_1_simple_question_with_citation(ask):
    run = await ask()
    assert run["status"] == "completed" and "30 days" in run["answer"]
    cited = [e for e in run["evidence"] if e["cited"]]
    assert cited and "30 days" in cited[0]["text"] and cited[0]["source_name"] == "operations_handbook.docx"
    assert run["verification"]["claims_supported"] == 1


async def test_2_multi_hop_resolves_dependencies(ask, llm):
    llm.on["Classification"] = lambda p: {"analysis": "two", "multi_hop": True, "source": "database"}
    llm.on["ResearchPlan"] = lambda p: {"sub_questions": [
        {"expected": "region", "question": "Which region sold the most units?", "source": "database", "uses_answers_of": []},
        {"expected": "manager", "question": "Who manages that region?", "source": "documents", "uses_answers_of": [1]}]}
    llm.on["SqlQuery"] = lambda p: {"sql": "SELECT region, SUM(units) AS total FROM sales_dataset GROUP BY region "
                                           "ORDER BY total DESC LIMIT 1"}
    llm.on["Judgement"] = lambda p: {"found": "South, 71 units", "missing": "", "sufficient": True}
    llm.on["ResolvedQuestion"] = lambda p: {"question": "Who manages the South region?"}
    llm.on["text"] = lambda p: "South sold 71 units [1]. Daniel Okafor manages the South region [2]."
    run = await ask("Which region sold the most units, and who manages it?")
    assert run["status"] == "completed", run
    assert {e["source_type"] for e in run["evidence"]} == {"database", "document"}
    assert run["tasks"][1]["depends_on"] == [0] and run["tasks"][1]["question"] == "Who manages the South region?"
    assert run["verification"]["claims_supported"] == 2


async def test_4_weak_evidence_is_rewritten_and_retried(ask, llm):
    verdicts = iter([False, True])
    llm.on["Judgement"] = lambda p: {"found": "30 days", "missing": "period", "sufficient": next(verdicts)}
    llm.on["RewrittenQuery"] = lambda p: {"query": "furniture returned within days delivery", "source": "documents"}
    run = await ask()
    assert run["status"] == "completed" and run["retries"] == 1
    assert nodes(run).count("rewriter") == 1 and nodes(run).count("document_retriever") == 2
    queries = [s["query"] for s in run["trace"] if s["node"] == "document_retriever"]
    assert len(set(queries)) == 2


async def test_retries_stop_at_the_limit(ask, llm):
    llm.on["Judgement"] = lambda p: {"found": "nothing", "missing": "x", "sufficient": False}
    run = await ask(limits={"max_retries": 1})
    assert run["retries"] == 1 and run["status"] == "insufficient"


async def test_5_database_question_runs_safe_sql(ask, llm):
    llm.on["Classification"] = lambda p: {"analysis": "sum", "multi_hop": False, "source": "database"}
    llm.on["SqlQuery"] = lambda p: {"sql": "SELECT SUM(units) AS total FROM sales_dataset"}
    llm.on["text"] = lambda p: "239 units were sold in total [1]."
    run = await ask("How many units were sold in total?")
    assert run["status"] == "completed" and run["evidence"][0]["meta"]["rows"] == [[239]]


async def test_unsafe_sql_from_the_model_never_runs(ask, llm, client):
    llm.on["Classification"] = lambda p: {"analysis": "x", "multi_hop": False, "source": "database"}
    llm.on["SqlQuery"] = lambda p: {"sql": "DROP TABLE customers"}
    run = await ask("Delete all customers", sources=["database"])
    assert run["status"] == "insufficient" and not run["evidence"]
    assert "Query rejected" in [s["action"] for s in run["trace"]]
    assert (await client.get("/api/datasets/customers/preview")).json()["rows"]


async def test_6_unsupported_question_reports_insufficient_evidence(ask, llm):
    llm.on["Judgement"] = lambda p: {"found": "nothing", "missing": "the winner", "sufficient": False}
    run = await ask("Who won the 1998 World Cup final?")
    assert run["status"] == "insufficient" and "could not find enough evidence" in run["answer"]
    assert llm.count("text") == 0 and not any(e["cited"] for e in run["evidence"])


async def test_answer_that_fails_verification_is_withheld(ask, llm):
    llm.on["Verdicts"] = lambda p: {"contradiction": "", "verdicts": [{"claim": 1, "evidence": [], "supported": False}]}
    run = await ask()
    assert run["status"] == "insufficient" and "30 days" not in run["answer"] and "withheld" in run["answer"]


@pytest.mark.parametrize("limits,word", [({"max_retrieval_ops": 1}, "Retrieval"), ({"max_llm_calls": 5}, "Model call"),
                                         ({"token_budget": 6000}, "Token")])
async def test_7_small_budgets_stop_the_run(ask, llm, limits, word):
    llm.on["Classification"] = lambda p: {"analysis": "x", "multi_hop": True, "source": "documents"}
    llm.on["ResearchPlan"] = lambda p: {"sub_questions": [
        {"expected": "x", "question": f"What about furniture returns, part {i}?", "source": "documents",
         "uses_answers_of": []} for i in range(4)]}
    run = await ask(limits=limits)
    assert run["status"] == "partial", run["answer"]
    assert word in run["plan"]["stopped"] and "budget" in nodes(run) and "stopped early" in run["answer"]
    assert run["usage"]["llm_calls"] <= limits.get("max_llm_calls", 99)
    assert run["usage"]["input_tokens"] + run["usage"]["output_tokens"] <= limits.get("token_budget", 10**9)
    assert run["tool_calls"] <= limits.get("max_retrieval_ops", 99)


async def test_8_baseline_is_a_single_pass(ask, llm):
    run = await ask(system="baseline")
    assert nodes(run) == ["document_retriever", "generator"] and run["usage"]["llm_calls"] == 1


async def test_9_trace_covers_every_stage(ask):
    run = await ask()
    assert nodes(run) == ["classifier", "router", "document_retriever", "grader", "aggregator", "generator", "verifier"]
    assert [s["step"] for s in run["trace"]] == list(range(1, 8))
    assert all(s["status"] != "running" and s["duration_ms"] >= 0 for s in run["trace"])


async def test_10_interrupted_run_resumes_after_restart(client, samples, llm):
    """Stop the engine while the answer is being written, start it again, and resume from the checkpoint."""
    reached, hold = asyncio.Event(), {"on": True}

    async def slow(token: str) -> None:
        reached.set()
        await asyncio.sleep(30 if hold["on"] else 0)

    original = manager._emit

    async def emit(run_id, live, event):
        if event["type"] == "token":
            await slow(event["text"])
        await original(run_id, live, event)

    manager._emit = emit
    try:
        run_id = (await client.post("/api/research", json={"question": "Return period for furniture?"})).json()["run_id"]
        await asyncio.wait_for(reached.wait(), 10)
        await manager.stop()
        await manager.start()
        run = (await client.get(f"/api/research/{run_id}")).json()
        assert run["status"] == "interrupted" and len(run["trace"]) >= 5
        before = llm.count("Classification")
        hold["on"] = False
        assert (await client.post(f"/api/research/{run_id}/resume")).status_code == 202
        await client.get(f"/api/research/{run_id}/stream")
    finally:
        manager._emit = original
    run = (await client.get(f"/api/research/{run_id}")).json()
    assert run["status"] == "completed" and llm.count("Classification") == before
    assert nodes(run).count("classifier") == 1 and nodes(run)[-1] == "verifier"


# ----- streaming, control, history -----

async def test_stream_replays_finished_runs(ask, client):
    run = await ask()
    text = (await client.get(f"/api/research/{run['id']}/stream")).text
    events = [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]
    assert [e["type"] for e in events] == ["step"] * 7 + ["done"] and events[-1]["status"] == "completed"


async def test_cancel_then_conflicts(client, samples, llm, monkeypatch):
    async def forever(*_a, **_k):
        await asyncio.sleep(30)
    monkeypatch.setattr("app.graph.nodes.document_search", forever)
    run_id = (await client.post("/api/research", json={"question": "Slow question?"})).json()["run_id"]
    await asyncio.sleep(0.1)
    assert (await client.delete(f"/api/research/{run_id}")).status_code == 409
    assert (await client.post(f"/api/research/{run_id}/cancel")).status_code == 202
    run = (await client.get(f"/api/research/{run_id}")).json()
    assert run["status"] == "cancelled" and run["error"]
    assert (await client.post(f"/api/research/{run_id}/cancel")).status_code == 409


async def test_follow_up_uses_the_conversation(ask, llm):
    first = await ask()
    llm.on["Classification"] = lambda p: {"analysis": "x", "full_question": "What is the restocking fee for furniture?",
                                          "multi_hop": False, "source": "documents"}
    second = await ask("And the restocking fee?", session_id=first["session_id"])
    assert "Conversation so far" in next(p for t, p in reversed(llm.calls) if t == "Classification")
    assert second["tasks"][0]["question"] == "What is the restocking fee for furniture?"
    assert len(second["session_runs"]) == 2


async def test_history_search_export_and_delete(ask, client):
    run = await ask("What is the furniture return period, exactly?")
    found = (await client.get("/api/research", params={"q": "PERIOD, exact"})).json()
    assert [r["id"] for r in found] == [run["id"]] and found[0]["created_at"].endswith("Z")
    report = await client.get(f"/api/research/{run['id']}/export")
    assert "## Research trace" in report.text and "attachment" in report.headers["content-disposition"]
    assert (await client.delete(f"/api/research/{run['id']}")).status_code == 204
    assert (await client.get(f"/api/research/{run['id']}")).status_code == 404


@pytest.mark.parametrize("body", [{}, {"question": " "}, {"question": "x" * 5000},
                                  {"question": "fine?", "options": {"sources": []}},
                                  {"question": "fine?", "options": {"sources": ["shell"]}},
                                  {"question": "fine?", "options": {"limits": {"max_retries": 99}}}])
async def test_invalid_requests(client, llm, body):
    assert (await client.post("/api/research", json=body)).status_code == 422


async def test_other_sites_and_hosts_are_refused(client, llm):
    res = await client.post("/api/documents/samples", headers={"Origin": "https://evil.example"})
    assert res.status_code == 403
    assert (await client.get("/api/health", headers={"Host": "evil.example"})).status_code == 400


async def test_model_offline_is_explained(client, samples, llm):
    llm.models = []
    res = await client.post("/api/research", json={"question": "Anything at all?"})
    assert res.status_code == 503 and "ollama pull" in res.json()["detail"]


# ----- documents -----

async def test_upload_dedupe_query_and_delete(client, samples, llm, ask):
    file = ("orders.csv", io.BytesIO(b"item,qty\nZephyr lamp,5\nQuill,9\n"), "text/csv")
    doc = (await client.post("/api/documents/upload", files={"file": file})).json()
    detail = (await client.get(f"/api/documents/{doc['id']}")).json()
    assert detail["status"] == "indexed" and "Zephyr lamp" in detail["chunks"][0]["text"]
    assert (await client.get("/api/datasets/orders/preview")).json()["rows"] == [["Zephyr lamp", 5], ["Quill", 9]]
    file[1].seek(0)
    again = (await client.post("/api/documents/upload", files={"file": file})).json()
    assert again["duplicate"] and again["id"] == doc["id"]

    llm.on["text"] = lambda p: "There are 5 Zephyr lamps [1]."
    assert "Zephyr" in (await ask("How many Zephyr lamp items?"))["evidence"][0]["text"]
    assert (await client.delete(f"/api/documents/{doc['id']}")).status_code == 204
    # SQLite reuses row ids, so a same-sized replacement must not be served from the old index.
    other = ("orders2.csv", io.BytesIO(b"item,qty\nMarble vase,3\n"), "text/csv")
    replacement = (await client.post("/api/documents/upload", files={"file": other})).json()
    run = await ask("How many Zephyr lamp or Marble vase items?")
    texts = " ".join(e["text"] for e in run["evidence"])
    assert "Marble vase" in texts and "Zephyr" not in texts
    assert (await client.get("/api/datasets/orders/preview")).status_code == 404
    await client.delete(f"/api/documents/{replacement['id']}")


async def test_research_can_be_limited_to_files(samples, ask):
    only = samples["rag_fundamentals.txt"]["id"]
    run = await ask("What is retrieval?", document_ids=[only], sources=["documents"])
    assert {e["source_name"] for e in run["evidence"]} == {"rag_fundamentals.txt"}


async def test_bad_upload_and_missing_document(client, llm):
    res = await client.post("/api/documents/upload", files={"file": ("x.pdf", b"not a pdf", "application/pdf")})
    assert res.status_code == 422 and "valid PDF" in res.json()["detail"]
    assert (await client.get("/api/documents/nope")).status_code == 404


# ----- evaluation and analytics -----

async def test_evaluation_and_analytics(client, samples, llm):
    from app.evaluation import evaluator
    ev = await evaluator.start("both", question_ids=["simple-01", "insuff-01"])
    assert ev.total == 4
    await evaluator.wait(ev.id)
    out = (await client.get("/api/evaluate/results")).json()
    assert out["evaluation"]["status"] == "completed" and len(out["results"]) == 4
    systems = (await client.get("/api/analytics/comparison")).json()["systems"]
    assert systems["agentic"]["n"] == systems["baseline"]["n"] == 2
    overview = (await client.get("/api/analytics/overview")).json()
    assert overview["total_requests"] >= 1 and overview["estimated_cost_usd"] == 0
    assert all("insuff" not in h["question"] for h in overview["history"])


async def test_a_shared_app_needs_the_password_everywhere(client, monkeypatch):
    monkeypatch.setattr(settings, "share_password", "a-long-password")
    for path in ("/", "/api/health", "/api/documents", "/api/research", "/docs", "/openapi.json"):
        res = await client.get(path)
        assert res.status_code == 401 and res.headers["www-authenticate"].startswith("Basic"), path
    for header in ("Basic !!!", "Basic", "Bearer a-long-password", "Basic YTpiYWQ="):
        assert (await client.get("/api/health", headers={"Authorization": header})).status_code == 401
    assert (await client.get("/api/health", auth=("guest", "a-long-password"))).status_code == 200
    res = await client.post("/api/system/models/pull", json={"model": "x"}, auth=("guest", "a-long-password"))
    assert res.status_code == 403
