"""Per-run execution context: budgets, usage accounting, model calls and trace emission."""
import json
import time
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from typing import TypeVar

from pydantic import BaseModel, Field, ValidationError

from app.core.config import settings
from app.core.errors import BudgetExceeded, ModelOutputError
from app.core.logging import get_logger
from app.services.llm import OllamaClient, TokenCallback, ollama

logger = get_logger(__name__)
M = TypeVar("M", bound=BaseModel)
CHARS_PER_TOKEN = 3.5


def json_shape(schema: dict, defs: dict | None = None) -> str:
    """Describe a schema as a one-line example. Keys are sorted because Ollama generates them in that order."""
    defs = defs or schema.get("$defs", {})
    if "$ref" in schema:
        return json_shape(defs[schema["$ref"].rsplit("/", 1)[-1]], defs)
    if "enum" in schema:
        return " or ".join(f'"{v}"' for v in schema["enum"])
    if "const" in schema:
        return f'"{schema["const"]}"'
    if schema.get("type") == "object":
        return "{" + ", ".join(f'"{k}": {json_shape(v, defs)}' for k, v in sorted(schema["properties"].items())) + "}"
    if schema.get("type") == "array":
        return f"[{json_shape(schema['items'], defs)}, ...]"
    return {"boolean": "true or false", "integer": "number", "number": "number"}.get(schema.get("type", ""), '"text"')


class Limits(BaseModel):
    """Hard limits for one run. Requests may lower or raise them within these bounds."""
    max_sub_questions: int = Field(default_factory=lambda: settings.max_sub_questions, ge=1, le=8)
    max_retries: int = Field(default_factory=lambda: settings.max_retries_per_subq, ge=0, le=4)
    max_retrieval_ops: int = Field(default_factory=lambda: settings.max_retrieval_ops, ge=1, le=40)
    max_llm_calls: int = Field(default_factory=lambda: settings.max_llm_calls, ge=0, le=80)
    token_budget: int = Field(default_factory=lambda: settings.token_budget, ge=0, le=500_000)
    cost_budget_usd: float = Field(default_factory=lambda: settings.cost_budget_usd, ge=0)
    timeout_s: int = Field(default_factory=lambda: settings.request_timeout_s, ge=10, le=3600)
    top_k: int = Field(default_factory=lambda: settings.max_chunks_per_source, ge=1, le=12)


class Usage(BaseModel):
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    retrieval_ops: int = 0
    elapsed_ms: int = 0

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def cost_usd(self) -> float:
        return round(self.input_tokens / 1e6 * settings.input_price_per_m
                     + self.output_tokens / 1e6 * settings.output_price_per_m, 6)


class Step:
    """Mutable record of a step while it runs."""

    def __init__(self, node: str, action: str, **fields):
        self.node, self.action, self.status = node, action, "success"
        self.fields = {"detail": "", "query": "", "source": "", "evidence_count": None, "grade": None,
                       "retry_count": 0, "task": None, "tasks": None} | fields

    def update(self, action: str | None = None, status: str | None = None, **fields) -> None:
        self.action = action or self.action
        self.status = status or self.status
        self.fields |= fields


async def _discard(_event: dict) -> None:
    return None


class RunContext:
    # Calls and tokens held back so that a stopped run can still write and verify its answer.
    RESERVED_CALLS = 2
    RESERVED_TOKENS = 4000

    def __init__(self, run_id: str, limits: Limits, model: str | None = None, usage: Usage | None = None,
                 emit: Callable[[dict], Awaitable[None]] = _discard, next_step: int = 1,
                 client: OllamaClient | None = None):
        self.run_id, self.limits = run_id, limits
        self.model = model or settings.llm_model
        self.usage = usage or Usage()
        self.emit = emit
        self.next_step = next_step
        self.client = client or ollama
        self._started = time.monotonic()
        self._elapsed_before = self.usage.elapsed_ms

    @property
    def elapsed_ms(self) -> int:
        return self._elapsed_before + int((time.monotonic() - self._started) * 1000)

    def snapshot(self) -> dict:
        self.usage.elapsed_ms = self.elapsed_ms
        return self.usage.model_dump()

    def stop_reason(self) -> str:
        """Why research must stop now, or an empty string if it may continue."""
        u, lim = self.usage, self.limits
        if u.retrieval_ops >= lim.max_retrieval_ops:
            return f"Retrieval limit reached ({u.retrieval_ops}/{lim.max_retrieval_ops} operations)"
        if u.llm_calls + self.RESERVED_CALLS >= lim.max_llm_calls:
            return (f"Model call limit reached ({u.llm_calls}/{lim.max_llm_calls}, "
                    f"{self.RESERVED_CALLS} held for the answer)")
        if u.tokens + self.RESERVED_TOKENS >= lim.token_budget:
            return (f"Token budget reached ({u.tokens:,}/{lim.token_budget:,}, "
                    f"{self.RESERVED_TOKENS:,} held for the answer)")
        if settings.input_price_per_m + settings.output_price_per_m > 0 and u.cost_usd >= lim.cost_budget_usd:
            return f"Cost budget reached (${u.cost_usd:.4f}/${lim.cost_budget_usd:.2f})"
        if self.elapsed_ms >= lim.timeout_s * 1000:
            return f"Time limit reached ({lim.timeout_s}s)"
        return ""

    def _check_call(self, messages: list[dict], max_tokens: int) -> None:
        u, lim = self.usage, self.limits
        if u.llm_calls >= lim.max_llm_calls:
            raise BudgetExceeded(f"Model call limit reached ({lim.max_llm_calls})")
        estimate = int(sum(len(m["content"]) for m in messages) / CHARS_PER_TOKEN) + max_tokens
        if u.tokens + estimate > lim.token_budget:
            raise BudgetExceeded(f"The next model call would exceed the {lim.token_budget:,} token budget")

    def count_retrieval(self) -> None:
        if self.usage.retrieval_ops >= self.limits.max_retrieval_ops:
            raise BudgetExceeded(f"Retrieval limit reached ({self.limits.max_retrieval_ops})")
        self.usage.retrieval_ops += 1

    async def llm_text(self, messages: list[dict], max_tokens: int = 600, schema: dict | None = None,
                       on_token: TokenCallback | None = None) -> str:
        self._check_call(messages, max_tokens)
        self.usage.llm_calls += 1
        result = await self.client.chat(messages, model=self.model, schema=schema, max_tokens=max_tokens,
                                        on_token=on_token)
        self.usage.input_tokens += result.input_tokens
        self.usage.output_tokens += result.output_tokens
        logger.info("llm call", extra={"run_id": self.run_id, "in": result.input_tokens,
                                       "out": result.output_tokens, "ms": result.duration_ms})
        return result.text

    async def llm_json(self, messages: list[dict], schema: type[M], max_tokens: int = 300) -> M:
        """Schema-constrained call. One retry with more room, because truncation is the usual failure."""
        spec = schema.model_json_schema()
        messages = [*messages[:-1], messages[-1] | {"content": messages[-1]["content"] +
                                                    f"\nReply with JSON on a single line: {json_shape(spec)}"}]
        for attempt in (1, 2):
            text = await self.llm_text(messages, max_tokens * attempt, spec)
            try:
                return schema.model_validate(json.loads(text))
            except (ValueError, ValidationError) as exc:
                logger.warning("invalid model output", extra={"run_id": self.run_id, "schema": schema.__name__,
                                                              "error": str(exc)[:200]})
        raise ModelOutputError(f"The model did not return valid {schema.__name__} output.")

    @asynccontextmanager
    async def step(self, node: str, action: str, **fields):
        """Trace one unit of work: announce it, time it, and record the outcome, including failures."""
        step, number = Step(node, action, **fields), self.next_step
        self.next_step += 1
        started = time.perf_counter()

        def event(status: str) -> dict:
            return {"type": "step", "step": number, "node": node, "action": step.action, "status": status,
                    "duration_ms": int((time.perf_counter() - started) * 1000), **step.fields}

        await self.emit(event("running"))
        try:
            yield step
        except Exception as exc:
            step.fields["detail"] = str(exc)[:500] or type(exc).__name__
            await self.emit(event("error"))
            raise
        await self.emit(event(step.status))
