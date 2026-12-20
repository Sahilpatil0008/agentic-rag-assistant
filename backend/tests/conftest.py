"""Test setup: isolated SQLite database per session."""
import os
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_agentic_rag.db")
import pytest
from app.database.session import init_db


@pytest.fixture(scope="session", autouse=True)
def _db():
    init_db()
    yield
