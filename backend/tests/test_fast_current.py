"""Questions about news and about one day, with the search services replaced."""
from datetime import UTC, date, datetime, timedelta
from email.utils import format_datetime

import httpx
import numpy as np
import pytest

from app.fast import current, engine
from app.fast.models import Span
from app.services.run_context import Limits, RunContext
from app.services.runs import build_catalog
from app.tools import web_search as web

TODAY = date(2026, 12, 25)


@pytest.mark.parametrize("question, expected, day", [
    ("explain about yestardays india vs shrilanka match", "explain about india vs shrilanka match 24 December 2026", 24),
    ("Who won last night's match?", "Who won match 24 December 2026", 24),
    ("What happened today?", "What happened 25 December 2026", 25),
    ("the day before yesterday's news", "news 23 December 2026", 23),
])
def test_relative_days(question, expected, day):
    text, found = current.with_date(question, TODAY)
    assert text.removeprefix("the ") == expected and found == date(2026, 12, day)


def test_other_questions_keep_their_words():
    assert current.with_date("Which region sold the most units?", TODAY) == ("Which region sold the most units?", None)


def test_the_search_leaves_out_polite_words():
    assert current.query("explain about india vs shrilanka cricket match").lower() == "india vs shrilanka cricket match"
    assert current.query("tell me about quantum computing").lower() == "quantum computing"


@pytest.mark.parametrize("text", ["on 24 December 2026", "December 24, 2026", "Dec 24", "24th Dec", "2026-12-24"])
def test_dates_in_text(text):
    assert current.mentions(text, date(2026, 12, 24)) and not current.mentions(text, date(2026, 12, 2))


def test_both_teams_must_be_there():
    asked = current.subject("explain about india vs shrilanka cricket match 24 December 2026", date(2026, 12, 24))
    assert asked == {"india", "shrilanka"}
    assert current.is_about(asked, "Kishan hits 82 as India beat Sri Lanka by 30 runs")
    assert not current.is_about(asked, "India beat Australia by 5 wickets")


def feed(*items: tuple[str, datetime]) -> str:
    rows = "".join(f"<item><title>{t}</title><link>https://news.google.com/rss/articles/{n}</link>"
                   f"<pubDate>{format_datetime(d, usegmt=True)}</pubDate></item>" for n, (t, d) in enumerate(items))
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{rows}</channel></rss>'


@pytest.fixture
def news(monkeypatch, client):
    """Google News answers with two headlines, and all other services refuse."""
    yesterday = datetime.now(UTC) - timedelta(days=1)
    text = feed(("India beat Sri Lanka by 30 runs to seal the series - Example News", yesterday),
                ("India beat Sri Lanka by 7 wickets in the first match - Example News", yesterday - timedelta(days=3)))
    monkeypatch.setattr(web, "_transport", httpx.MockTransport(
        lambda r: httpx.Response(200, text=text) if r.url.host == "news.google.com" else httpx.Response(429)))

    class Models:
        async def embed(self, texts, query=False):
            return np.ones((len(texts), 4), dtype=np.float32) / 2

        async def read(self, question, text):
            return Span(0, 1, -8.0)

        def word_rank(self, word):
            return 1
    monkeypatch.setattr(engine, "models", Models())
    monkeypatch.setattr(web, "ollama", Models())


async def run(question: str, *sources: str) -> dict:
    catalog = await build_catalog({"sources": list(sources)})
    return await engine.run_fast(RunContext("test", Limits()), {"question": question, "history": [], "catalog": catalog})


async def test_yesterdays_match(news):
    result = await run("explain about yestardays india vs shrilanka cricket match", "documents", "web")
    assert result["status"] == "completed" and result["tasks"][0]["source"] == "web"
    assert "by 30 runs" in result["answer"] and "7 wickets" not in result["answer"]  # that was another day


async def test_another_match_is_not_an_answer(news):
    result = await run("who won yesterday's india vs australia match", "web")
    assert result["status"] == "insufficient" and "beat" not in result["answer"]


async def test_says_what_to_do_when_the_web_is_off_or_silent(news, monkeypatch):
    assert "Turn on Web" in (await run("explain yesterday's match", "documents"))["answer"]
    monkeypatch.setattr(web, "_transport", httpx.MockTransport(lambda r: httpx.Response(429)))
    assert "did not respond" in (await run("explain yesterday's match", "web"))["answer"]


async def test_names_without_a_capital_letter_are_not_corrected(client, monkeypatch):
    known = {"India", "indie", "sail", "cricket"}

    class Models:
        def word_rank(self, word):
            return 1 if word in known else None
    monkeypatch.setattr(engine, "models", Models())
    assert await engine._correct_spelling("india cricke sahil", [], ["none"]) == "india cricket sahil"
