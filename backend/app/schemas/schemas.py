"""Pydantic request/response schemas."""
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any


class ResearchRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)
    session_id: Optional[str] = None
    sources: List[str] = Field(default_factory=lambda: ["documents", "web", "database"])
    max_sub_questions: Optional[int] = None


class TraceStep(BaseModel):
    step: int
    node: str
    action: str
    status: str = "success"
    detail: str = ""
    duration_ms: int = 0
    evidence_count: int = 0
    grade: Optional[float] = None
    retry_count: int = 0
    timestamp: str = ""


class Citation(BaseModel):
    id: str
    source_type: str
    source_name: str
    source_ref: str
    page_number: Optional[int] = None
    snippet: str = ""


class ResearchResponse(BaseModel):
    run_id: str
    session_id: str
    status: str
    answer: str
    answer_markdown: str
    confidence: float
    coverage: float
    citations: List[Citation] = []
    trace: List[TraceStep] = []
    plan: Dict[str, Any] = {}
    metrics: Dict[str, Any] = {}
    llm_mode: str = "extractive"


class DocumentOut(BaseModel):
    id: str
    filename: str
    file_type: str
    status: str
    chunk_count: int
    error: str = ""


class EvaluateRequest(BaseModel):
    system: str = "both"  # agentic | baseline | both
    category: Optional[str] = None
    limit: Optional[int] = None


class HealthResponse(BaseModel):
    status: str
    llm_mode: str
    openai_configured: bool
    tavily_configured: bool
    database: str
