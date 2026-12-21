"""LLM service: real OpenAI integration when configured; extractive synthesis otherwise.

Extractive mode is NOT a fake LLM: it composes the answer strictly from retrieved
evidence sentences (no invented content), which keeps the system fully functional
offline while the OpenAI path is used whenever OPENAI_API_KEY is set.
"""
import json
import re
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)


class LLMService:
    def __init__(self):
        self.mode = "openai" if settings.openai_api_key else "extractive"
        self.model = settings.openai_model if self.mode == "openai" else "extractive-local"
        self.input_tokens = 0
        self.output_tokens = 0
        self.calls = 0

    @property
    def total_tokens(self):
        return self.input_tokens + self.output_tokens

    @property
    def cost_usd(self):
        return (self.input_tokens / 1e6 * settings.input_price_per_m
                + self.output_tokens / 1e6 * settings.output_price_per_m)

    def _openai_chat(self, system: str, user: str, max_tokens: int = 1200) -> str:
        from openai import OpenAI
        client = OpenAI(api_key=settings.openai_api_key)
        resp = client.chat.completions.create(
            model=settings.openai_model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            max_tokens=max_tokens, temperature=0.2,
        )
        usage = resp.usage
        if usage:
            self.input_tokens += usage.prompt_tokens or 0
            self.output_tokens += usage.completion_tokens or 0
        self.calls += 1
        return resp.choices[0].message.content or ""

    def chat(self, system: str, user: str, max_tokens: int = 1200) -> str:
        """Chat completion; raises a clear error if OpenAI is required but unconfigured."""
        if self.mode != "openai":
            raise RuntimeError(
                "OpenAI API key is not configured (set OPENAI_API_KEY). "
                "The system is running in extractive mode; generative LLM calls are unavailable."
            )
        return self._openai_chat(system, user, max_tokens)

    # ---------- Extractive helpers (offline mode) ----------
    _STOP = {"what", "is", "the", "a", "an", "of", "in", "on", "for", "and", "or", "how",
             "do", "does", "did", "are", "was", "were", "to", "from", "with", "that",
             "this", "it", "its", "be", "can", "should", "when", "which", "who", "whom",
             "why", "me", "my", "please", "show", "list", "tell", "into", "using", "use"}

    @staticmethod
    def _split_sentences(text: str) -> list[str]:
        """Split evidence text into sentence-like segments, dropping headings."""
        out: list[str] = []
        for line in re.split(r"[\r\n]+", text.strip()):
            for part in re.split(r"(?<=[.!?])\s+", line.strip()):
                part = part.strip()
                if not part or len(part) < 40:
                    continue
                if not part.endswith((".", "!", "?")):
                    continue  # heading or fragment
                out.append(part)
        return out

    @staticmethod
    def _overlap(a: str, b: str) -> float:
        ta = set(re.findall(r"[a-z0-9]+", a.lower()))
        tb = set(re.findall(r"[a-z0-9]+", b.lower()))
        if not ta or not tb:
            return 0.0
        return len(ta & tb) / len(ta | tb)

    def extractive_answer(self, question: str, evidence: list[dict]) -> str:
        """Compose an answer strictly from evidence sentences ranked by question overlap.

        NLP pipeline: the question is spell-corrected against the evidence
        vocabulary and both sides are stemmed, so "retrievel augmentd ..." still
        matches "Retrieval-Augmented Generation ...". Sentences are scored by
        recall of question content-words — only retrieved text is ever cited.
        """
        from app.retrieval.nlp import Vocabulary, content_tokens
        if not evidence:
            return ("I could not find sufficient evidence in the available sources to answer "
                    "this question. Please upload relevant documents or enable web search and try again.")
        vocab = Vocabulary.from_texts(ev.get("text", "") for ev in evidence)
        q_words = set(vocab.normalize(question)) or set(content_tokens(question))
        scored = []
        for ev in evidence:
            for s in self._split_sentences(ev.get("text", "")):
                s_words = set(content_tokens(s))
                hit = len(q_words & s_words) / len(q_words)
                if hit <= 0:
                    continue
                # small bonus for evidence retrieved with higher similarity
                scored.append((hit + 0.05 * float(ev.get("retrieval_score") or 0), s, ev))
        scored.sort(key=lambda x: x[0], reverse=True)
        picked, seen = [], set()
        for score, s, ev in scored:
            # 0.15 ≈ one content-word match on a short question; answers at least one
            # part of a multi-part question without admitting zero-overlap noise.
            if score < 0.15:
                break
            key = s[:60]
            if key in seen:
                continue
            seen.add(key)
            picked.append((s, ev))
            if len(picked) >= 5:
                break
        if not picked:
            # No evidence sentence actually addresses the question: report honestly
            # instead of padding with irrelevant text.
            return ("I could not find sufficient evidence in the available sources to answer "
                    "this question. Please upload relevant documents or enable web search and try again.")
        lines = [f"{s} [{ev['id'][:8]}]" for s, ev in picked]
        return " ".join(lines)
