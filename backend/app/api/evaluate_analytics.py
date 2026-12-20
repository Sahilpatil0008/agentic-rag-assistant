"""Evaluation + Analytics APIs."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.database.models import ResearchRun, EvaluationResult, Evidence
from app.schemas.schemas import EvaluateRequest
from app.evaluation.evaluator import run_evaluation
from app.core.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter(tags=["evaluation", "analytics"])


@router.post("/api/evaluate")
def evaluate(req: EvaluateRequest, db: Session = Depends(get_db)):
    try:
        return run_evaluation(db, system=req.system, category=req.category, limit=req.limit)
    except Exception as e:
        logger.exception("Evaluation failed")
        raise HTTPException(500, f"Evaluation failed: {e}")


@router.get("/api/evaluate/results")
def eval_results(db: Session = Depends(get_db)):
    rows = db.query(EvaluationResult).order_by(EvaluationResult.created_at.desc()).limit(200).all()
    return [{"question_id": r.question_id, "category": r.category, "system": r.system,
             "accuracy": r.accuracy, "citation_precision": r.citation_precision,
             "citation_coverage": r.citation_coverage, "latency_ms": r.latency_ms,
             "tokens": r.tokens, "cost_usd": r.cost_usd, "tool_calls": r.tool_calls,
             "retries": r.retries} for r in rows]


@router.get("/api/analytics/overview")
def overview(db: Session = Depends(get_db)):
    total = db.query(func.count(ResearchRun.id)).scalar() or 0
    ok = db.query(func.count(ResearchRun.id)).filter(ResearchRun.status == "completed").scalar() or 0
    avg_lat = db.query(func.avg(ResearchRun.duration_ms)).scalar() or 0
    avg_tools = db.query(func.avg(ResearchRun.tool_calls)).scalar() or 0
    avg_retries = db.query(func.avg(ResearchRun.retries)).scalar() or 0
    tot_tokens = db.query(func.sum(ResearchRun.total_tokens)).scalar() or 0
    tot_cost = db.query(func.sum(ResearchRun.estimated_cost_usd)).scalar() or 0.0
    src_dist = db.query(Evidence.source_type, func.count(Evidence.id)).group_by(Evidence.source_type).all()
    return {"total_requests": total, "successful": ok, "avg_latency_ms": round(float(avg_lat), 1),
            "avg_tool_calls": round(float(avg_tools), 2), "avg_retries": round(float(avg_retries), 2),
            "total_tokens": int(tot_tokens), "estimated_cost_usd": round(float(tot_cost), 4),
            "source_distribution": {s: c for s, c in src_dist}}


@router.get("/api/analytics/comparison")
def comparison(db: Session = Depends(get_db)):
    rows = db.query(EvaluationResult.system, func.avg(EvaluationResult.accuracy),
                    func.avg(EvaluationResult.latency_ms), func.avg(EvaluationResult.tokens),
                    func.avg(EvaluationResult.cost_usd), func.count(EvaluationResult.id)
                    ).group_by(EvaluationResult.system).all()
    out = {}
    for system, acc, lat, tok, cost, n in rows:
        out[system] = {"accuracy": round(float(acc or 0), 4), "avg_latency_ms": round(float(lat or 0), 1),
                       "avg_tokens": round(float(tok or 0), 1), "avg_cost_usd": round(float(cost or 0), 5),
                       "n": n}
    return out
