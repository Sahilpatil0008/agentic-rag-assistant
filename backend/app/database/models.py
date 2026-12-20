"""Database models: users, documents, chunks, sessions, runs, tasks, evidence, tools, eval, usage."""
from sqlalchemy import (
    Column, Integer, String, Text, Float, Boolean, DateTime,
    ForeignKey, JSON, Index,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database.session import Base


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    name = Column(String(255), default="")
    created_at = Column(DateTime, server_default=func.now())


class Document(Base):
    __tablename__ = "documents"
    id = Column(String(36), primary_key=True)
    filename = Column(String(512), nullable=False)
    file_type = Column(String(32), nullable=False)
    file_size = Column(Integer, default=0)
    status = Column(String(32), default="pending")  # pending/indexed/failed
    chunk_count = Column(Integer, default=0)
    error = Column(Text, default="")
    content_hash = Column(String(64), default="", index=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
    chunks = relationship("DocumentChunk", back_populates="document", cascade="all, delete-orphan")


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(String(36), ForeignKey("documents.id"), nullable=False, index=True)
    chunk_index = Column(Integer, default=0)
    page_number = Column(Integer, nullable=True)
    text = Column(Text, nullable=False)
    embedding = Column(JSON, default=list)  # list[float] for SQLite; pgvector in Postgres mode
    metadata_json = Column(JSON, default=dict)
    document = relationship("Document", back_populates="chunks")
    __table_args__ = (Index("ix_chunks_doc_idx", "document_id", "chunk_index"),)


class ResearchSession(Base):
    __tablename__ = "research_sessions"
    id = Column(String(36), primary_key=True)
    title = Column(String(512), default="")
    created_at = Column(DateTime, server_default=func.now())
    messages = relationship("ResearchMessage", back_populates="session", cascade="all, delete-orphan")
    runs = relationship("ResearchRun", back_populates="session", cascade="all, delete-orphan")


class ResearchMessage(Base):
    __tablename__ = "research_messages"
    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(36), ForeignKey("research_sessions.id"), nullable=False, index=True)
    role = Column(String(16), nullable=False)  # user/assistant
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, server_default=func.now())
    session = relationship("ResearchSession", back_populates="messages")


class ResearchRun(Base):
    __tablename__ = "research_runs"
    id = Column(String(36), primary_key=True)
    session_id = Column(String(36), ForeignKey("research_sessions.id"), nullable=True, index=True)
    question = Column(Text, nullable=False)
    status = Column(String(32), default="running")  # running/completed/failed/insufficient
    answer = Column(Text, default="")
    answer_markdown = Column(Text, default="")
    confidence = Column(Float, default=0.0)
    coverage = Column(Float, default=0.0)
    model = Column(String(128), default="")
    llm_mode = Column(String(32), default="extractive")  # openai/extractive
    input_tokens = Column(Integer, default=0)
    output_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    estimated_cost_usd = Column(Float, default=0.0)
    tool_calls = Column(Integer, default=0)
    retries = Column(Integer, default=0)
    duration_ms = Column(Integer, default=0)
    trace_json = Column(JSON, default=list)
    plan_json = Column(JSON, default=dict)
    created_at = Column(DateTime, server_default=func.now())
    session = relationship("ResearchSession", back_populates="runs")
    tasks = relationship("ResearchTask", back_populates="run", cascade="all, delete-orphan")
    evidence = relationship("Evidence", back_populates="run", cascade="all, delete-orphan")
    tool_executions = relationship("ToolExecution", back_populates="run", cascade="all, delete-orphan")


class ResearchTask(Base):
    __tablename__ = "research_tasks"
    id = Column(String(36), primary_key=True)
    run_id = Column(String(36), ForeignKey("research_runs.id"), nullable=False, index=True)
    sub_question = Column(Text, nullable=False)
    source_preference = Column(String(32), default="auto")
    status = Column(String(32), default="pending")
    retry_count = Column(Integer, default=0)
    evidence_score = Column(Float, default=0.0)
    run = relationship("ResearchRun", back_populates="tasks")


class Evidence(Base):
    __tablename__ = "evidence"
    id = Column(String(36), primary_key=True)
    run_id = Column(String(36), ForeignKey("research_runs.id"), nullable=False, index=True)
    task_id = Column(String(36), ForeignKey("research_tasks.id"), nullable=True)
    source_type = Column(String(32), nullable=False)  # document/web/database
    source_name = Column(String(512), default="")
    source_ref = Column(String(1024), default="")  # URL or document id
    page_number = Column(Integer, nullable=True)
    text = Column(Text, nullable=False)
    retrieval_score = Column(Float, default=0.0)
    evidence_grade = Column(Float, default=0.0)
    retrieved_at = Column(DateTime, server_default=func.now())
    run = relationship("ResearchRun", back_populates="evidence")


class ToolExecution(Base):
    __tablename__ = "tool_executions"
    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String(36), ForeignKey("research_runs.id"), nullable=False, index=True)
    tool_name = Column(String(64), nullable=False)
    query = Column(Text, default="")
    status = Column(String(32), default="success")
    result_count = Column(Integer, default=0)
    duration_ms = Column(Integer, default=0)
    error = Column(Text, default="")
    created_at = Column(DateTime, server_default=func.now())
    run = relationship("ResearchRun", back_populates="tool_executions")


class EvaluationResult(Base):
    __tablename__ = "evaluation_results"
    id = Column(Integer, primary_key=True, autoincrement=True)
    question_id = Column(String(64), default="")
    question = Column(Text, default="")
    category = Column(String(32), default="")
    system = Column(String(32), default="")  # agentic/baseline
    answer = Column(Text, default="")
    accuracy = Column(Float, default=0.0)
    citation_precision = Column(Float, default=0.0)
    citation_coverage = Column(Float, default=0.0)
    retrieval_relevance = Column(Float, default=0.0)
    latency_ms = Column(Integer, default=0)
    tokens = Column(Integer, default=0)
    cost_usd = Column(Float, default=0.0)
    tool_calls = Column(Integer, default=0)
    retries = Column(Integer, default=0)
    created_at = Column(DateTime, server_default=func.now())


class UsageMetrics(Base):
    __tablename__ = "usage_metrics"
    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String(36), default="", index=True)
    model = Column(String(128), default="")
    input_tokens = Column(Integer, default=0)
    output_tokens = Column(Integer, default=0)
    cost_usd = Column(Float, default=0.0)
    created_at = Column(DateTime, server_default=func.now())
