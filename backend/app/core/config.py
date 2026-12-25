"""Application configuration. Every value can be overridden by an environment variable or `.env`."""
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(BACKEND_DIR.parent / ".env", ".env"), extra="ignore")

    app_name: str = "Agentic RAG Research Assistant"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    # Host names this server answers to. Blocks DNS-rebinding attacks from web pages. "*" turns the check off.
    allowed_hosts: str = "localhost,127.0.0.1"
    # When set, every page and request needs this password. `python run.py --share` sets it.
    share_password: str = ""
    # The built web app. When it exists the API serves it, so one process is enough for local use.
    frontend_dist: Path = BACKEND_DIR.parent / "frontend" / "dist"

    # Storage. SQLite needs no setup; PostgreSQL + pgvector is used by docker compose.
    data_dir: Path = BACKEND_DIR / "data"
    database_url: str = ""

    sample_dir: Path = BACKEND_DIR.parent / "sample_data"
    evaluation_dir: Path = BACKEND_DIR.parent / "evaluation"

    # "full" plans and writes with a language model in Ollama. "fast" finds and quotes answers with two small models in
    # this process: seconds instead of minutes on a small server, but it writes no text of its own.
    engine: Literal["full", "fast"] = "full"

    # Local models, served by Ollama. There is deliberately no API-key setting.
    ollama_base_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen3:4b-instruct"
    embedding_model: str = "nomic-embed-text"
    embedding_dim: int = 768
    llm_num_ctx: int = 8192
    llm_num_thread: int = 0  # 0 lets Ollama choose
    llm_call_timeout_s: int = 300

    # Cross-encoder reranker (ONNX, in-process). Falls back to fused scoring if it cannot load.
    reranker_enabled: bool = True
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    model_cache_dir: Path | None = None  # where the reranker is stored; default is DATA_DIR/models

    # Execution limits
    max_sub_questions: int = 5
    max_retries_per_subq: int = 2
    max_retrieval_ops: int = 15
    max_llm_calls: int = 30
    token_budget: int = 60_000
    cost_budget_usd: float = 1.0
    request_timeout_s: int = 900
    max_concurrent_runs: int = 1

    # Retrieval and grading
    chunk_size: int = 1000
    chunk_overlap: int = 150
    candidate_pool: int = 30
    max_chunks_per_source: int = 4
    evidence_threshold: float = 0.5
    min_relevance: float = 0.25

    # Ingestion
    max_document_mb: int = 25
    max_pdf_pages: int = 500
    max_indexed_table_rows: int = 400

    # SQL tool
    sql_max_rows: int = 50
    sql_timeout_s: float = 5.0

    # Keyless web search
    searxng_url: str = ""
    web_max_results: int = 4
    web_timeout_s: float = 10.0

    # Local inference has no API price. Set these to charge back compute cost.
    input_price_per_m: float = 0.0
    output_price_per_m: float = 0.0

    # Requests per minute, per client
    rate_limit_research: int = 20
    rate_limit_upload: int = 60

    @model_validator(mode="after")
    def _fast_engine(self):
        if self.engine == "fast":
            self.llm_model, self.embedding_model = "roberta-base-squad2", "nomic-embed-text-v1.5"
            self.embedding_dim = 768
        return self

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite+aiosqlite:///{self.data_dir / 'app.db'}"

    @property
    def is_postgres(self) -> bool:
        return self.db_url.startswith("postgresql")

    @property
    def datasets_path(self) -> Path:
        return self.data_dir / "datasets.db"

    @property
    def checkpoints_path(self) -> Path:
        return self.data_dir / "checkpoints.db"


settings = Settings()
