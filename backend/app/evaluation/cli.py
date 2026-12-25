"""Command-line evaluation: `python -m app.evaluation.cli --system both`. Writes JSON to evaluation/results/."""
import argparse
import asyncio
import json
from datetime import datetime

from sqlalchemy import select

from app.core.config import settings
from app.database.models import EvaluationResult, EvaluationRun
from app.database.session import SessionLocal
from app.evaluation import evaluator
from app.evaluation.report import FIELDS, summarise
from app.services.lifecycle import running_app
from app.services.llm import ollama


async def main(args: argparse.Namespace) -> None:
    async with running_app():
        if settings.engine == "fast":
            await asyncio.to_thread(ollama.wait, 300)
        ev = await evaluator.start(args.system, args.category, args.ids or None, args.limit, args.web)
        print(f"Evaluation {ev.id}: {ev.total} runs, skipped {ev.skipped or 'none'}", flush=True)
        done = 0
        waiter = asyncio.create_task(evaluator.wait(ev.id))
        while not waiter.done():
            await asyncio.wait([waiter], timeout=5)
            async with SessionLocal() as db:
                rows = list(await db.scalars(select(EvaluationResult).where(
                    EvaluationResult.evaluation_id == ev.id).order_by(EvaluationResult.id).offset(done)))
            for r in rows:
                done += 1
                print(f"[{done}/{ev.total}] {r.question_id:10} {r.system:8} acc={r.accuracy:.2f} {r.status:12} "
                      f"{r.latency_ms / 1000:6.1f}s retries={r.retries}", flush=True)
        async with SessionLocal() as db:
            ev = await db.get(EvaluationRun, ev.id)
            rows = list(await db.scalars(select(EvaluationResult).where(EvaluationResult.evaluation_id == ev.id)))
        summary = summarise(rows)
        path = settings.evaluation_dir / "results" / f"{datetime.now():%Y%m%d-%H%M%S}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"status": ev.status, "error": ev.error, "config": ev.config,
                                    "skipped": ev.skipped, "summary": summary,
                                    "results": [{"id": r.question_id, "category": r.category, "system": r.system,
                                                 "question": r.question, "status": r.status, "answer": r.answer,
                                                 **{f: getattr(r, f) for f in FIELDS}} for r in rows]}, indent=2))
        print(json.dumps(summary, indent=2))
        print(f"{ev.status} {ev.error}\nSaved {path}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--system", choices=["agentic", "baseline", "both"], default="both")
    p.add_argument("--category")
    p.add_argument("--ids", nargs="*")
    p.add_argument("--limit", type=int)
    p.add_argument("--web", action="store_true", help="include questions that need internet access")
    asyncio.run(main(p.parse_args()))
