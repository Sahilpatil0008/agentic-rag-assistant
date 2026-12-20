"""FastAPI application entrypoint."""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from app.core.config import settings
from app.database.session import init_db
from app.api import research, documents, evaluate_analytics
from app.schemas.schemas import HealthResponse

limiter = Limiter(key_func=get_remote_address)
app = FastAPI(title=settings.app_name, version="1.0.0",
              description="Multi-agent RAG research assistant with planning, tool routing, "
                          "evidence grading, retries and verified citations.")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)
app.include_router(research.router)
app.include_router(documents.router)
app.include_router(evaluate_analytics.router)


@app.on_event("startup")
def startup():
    init_db()


@app.get("/api/health", response_model=HealthResponse)
def health():
    return HealthResponse(
        status="ok",
        llm_mode="openai" if settings.openai_api_key else "extractive",
        openai_configured=bool(settings.openai_api_key),
        tavily_configured=bool(settings.tavily_api_key),
        database=settings.database_url.split("://")[0],
    )


@app.get("/")
def root():
    return {"name": settings.app_name, "docs": "/docs", "health": "/api/health"}
