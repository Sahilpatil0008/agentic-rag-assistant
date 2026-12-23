"""Single-pass RAG baseline: embed, top-k vector search, answer. No planning, grading, retries or verification.

It uses the same models, embeddings and indexed files as the agent, so differences come from the workflow alone.
CSV files and PDF tables are indexed as text too, which gives the baseline access to the same data.
"""
import uuid
from datetime import UTC, datetime

from app.agents.writer import CITATION, synthesize
from app.database.session import SessionLocal
from app.retrieval.search import vector_search
from app.services.run_context import RunContext

ABSTAIN = "The retrieved passages do not contain enough information to answer this question."


async def run_baseline(ctx: RunContext, question: str) -> dict:
    async with ctx.step("document_retriever", "Vector search", query=question, source="documents") as step:
        ctx.count_retrieval()
        async with SessionLocal() as db:
            hits = await vector_search(db, question, ctx.limits.top_k)
        step.update(f"{len(hits)} passages retrieved", evidence_count=len(hits), detail="Single pass, no grading")
    evidence = [{"id": str(uuid.uuid4()), "number": n, "task": 0, "source_type": "document", "source_name": h.filename,
                 "source_ref": h.document_id, "page_number": h.page_number, "text": h.text, "retrieval_score": h.score,
                 "evidence_grade": 0.0, "retrieved_at": datetime.now(UTC).isoformat(),
                 "meta": {"chunk_id": h.chunk_id, "similarity": round(h.similarity, 4)}}
                for n, h in enumerate(hits, start=1)]
    async with ctx.step("generator", "Writing the answer", evidence_count=len(evidence)) as step:
        async def on_token(token: str) -> None:
            await ctx.emit({"type": "token", "text": token})

        answer = ABSTAIN
        if evidence:
            answer, _ = await synthesize(ctx, question, evidence, [], on_token)
        cited = sorted({int(n) for g in CITATION.findall(answer) for n in g.split(",")})
        valid = [n for n in cited if n <= len(evidence)]
        step.update("Answer drafted", detail=f"Written by {ctx.model}")
    return {"answer": answer, "evidence": evidence, "rejected": [], "tasks": [], "plan": {},
            "status": "completed" if valid else "insufficient",
            "verification": {"citations": valid, "unknown_citations": [n for n in cited if n not in valid]},
            "usage": ctx.snapshot()}
