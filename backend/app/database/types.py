"""Embedding column: native `vector` on PostgreSQL, packed float32 on SQLite."""
import numpy as np
from pgvector.sqlalchemy import Vector
from sqlalchemy import LargeBinary
from sqlalchemy.types import TypeDecorator


class Embedding(TypeDecorator):
    impl = LargeBinary
    cache_ok = True

    def __init__(self, dim: int):
        super().__init__()
        self.dim = dim

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(Vector(self.dim))
        return dialect.type_descriptor(LargeBinary())

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        vec = np.asarray(value, dtype=np.float32)
        if vec.shape != (self.dim,):
            raise ValueError(f"Expected a {self.dim}-dimensional embedding, got {vec.shape}")
        return vec if dialect.name == "postgresql" else vec.tobytes()

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if dialect.name == "postgresql":
            return np.asarray(value, dtype=np.float32)
        return np.frombuffer(value, dtype=np.float32)
