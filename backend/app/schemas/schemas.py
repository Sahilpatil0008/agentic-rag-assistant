"""Request and response schemas."""
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from app.services.run_context import Limits

Source = Literal["documents", "database", "web"]
# SQLite drops the time zone. Every stored time is UTC, so say so, or browsers read it as local time.
UtcDatetime = Annotated[datetime, AfterValidator(lambda d: d if d.tzinfo else d.replace(tzinfo=UTC))]
MODEL_NAME = r"^[A-Za-z0-9][\w.\-/:]{0,127}$"


class ResearchOptions(BaseModel):
    sources: list[Source] = Field(default=["documents", "database"], min_length=1)
    document_ids: list[str] | None = Field(None, description="Limit document search to these files. Omit for all.")
    datasets: list[str] | None = Field(None, description="Limit SQL to these tables. Omit for all.")
    limits: Limits = Field(default_factory=Limits)
    model: str | None = Field(None, pattern=MODEL_NAME, description="An installed Ollama model.")


class ResearchRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    session_id: str | None = Field(None, max_length=36, description="Continue an earlier session.")
    system: Literal["agentic", "baseline"] = "agentic"
    options: ResearchOptions = Field(default_factory=ResearchOptions)

    @field_validator("question")
    @classmethod
    def _tidy(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 3:
            raise ValueError("Enter a question.")
        return v


class RunCreated(BaseModel):
    run_id: str
    session_id: str
    status: str


class Orm(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class EvidenceOut(Orm):
    id: str
    citation_number: int
    task_position: int
    source_type: str
    source_name: str
    source_ref: str
    page_number: int | None
    text: str
    retrieval_score: float
    evidence_grade: float
    cited: bool
    retrieved_at: UtcDatetime
    meta: dict[str, Any]


class TaskOut(Orm):
    position: int
    question: str
    expected_evidence: str
    source: str
    depends_on: list[int]
    status: str
    retry_count: int
    grade: dict[str, Any]


class UsageOut(Orm):
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class RunSummary(Orm):
    id: str
    session_id: str
    system: str
    question: str
    status: str
    model: str
    tool_calls: int
    retries: int
    duration_ms: int
    created_at: UtcDatetime


class SessionRun(BaseModel):
    id: str
    question: str
    status: str


class RunDetail(RunSummary):
    answer: str
    error: str
    plan: dict[str, Any]
    verification: dict[str, Any]
    options: dict[str, Any]
    tasks: list[TaskOut]
    evidence: list[EvidenceOut]
    usage: UsageOut | None
    trace: list[dict[str, Any]] = []
    session_runs: list[SessionRun] = []


class DatasetOut(Orm):
    id: str
    table_name: str
    row_count: int
    columns: list[dict[str, Any]]


class DocumentOut(Orm):
    id: str
    filename: str
    file_type: str
    file_size: int
    status: str
    stage: str
    error: str
    page_count: int | None
    chunk_count: int
    created_at: UtcDatetime
    datasets: list[DatasetOut] = []
    duplicate: bool = False


class ChunkOut(Orm):
    chunk_index: int
    page_number: int | None
    text: str


class DocumentDetail(DocumentOut):
    chunks: list[ChunkOut] = []


class EvaluateRequest(BaseModel):
    system: Literal["agentic", "baseline", "both"] = "both"
    category: Literal["simple", "multi-hop", "cross-source", "database", "insufficient"] | None = None
    question_ids: list[str] | None = None
    limit: int | None = Field(None, ge=1, le=200)
    web: bool = Field(False, description="Include cross-source questions, which need internet access.")


class PullRequest(BaseModel):
    model: str = Field(pattern=MODEL_NAME)
