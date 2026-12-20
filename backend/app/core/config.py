"""Application configuration via environment variables."""
from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    app_name: str = "Agentic RAG Research Assistant"
    debug: bool = False
    database_url: str = "sqlite:///./agentic_rag.db"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    tavily_api_key: str = ""
    # Execution limits
    max_sub_questions: int = 5
    max_retries_per_subq: int = 2
    max_retrieval_ops: int = 15
    max_llm_calls: int = 20
    token_budget: int = 30000
    cost_budget_usd: float = 1.0
    request_timeout_s: int = 180
    max_document_mb: int = 20
    max_chunks_per_source: int = 8
    # Ingestion
    chunk_size: int = 1000
    chunk_overlap: int = 200
    # Grading thresholds
    evidence_threshold: float = 0.55
    # Pricing (USD per 1M tokens) for cost estimation
    input_price_per_m: float = 0.15
    output_price_per_m: float = 0.60
    # Uploads
    upload_dir: str = "./uploads"

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
