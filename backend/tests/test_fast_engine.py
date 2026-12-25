"""The fast engine: question splitting, tables to SQL, and answers that only contain what a source says."""
import pytest

from app.core.config import settings
from app.fast import engine, tables
from app.fast.models import Span
from app.fast.questions import fill, follow_up, split
from app.services.run_context import Limits, RunContext
from app.services.runs import build_catalog
from app.tools.database_query import load_datasets


def test_questions_are_split_into_lookups():
    one, two = split("Which region sold the most units, and who manages that region?", 5)
    assert one.question == "Which region sold the most units?" and two.depends_on == [0]
    assert fill(two, "South") == "Who manages the South region?"
    one, two = split("What is the return period for the product category that sold the most units?", 5)
    assert one.question == "Which product category sold the most units?"
    assert fill(two, "Stationery") == "What is the return period for Stationery?"
    assert len(split("Which product sold the most units, and how many?", 5)) == 1
    assert len(split("How many smartwatches were recalled and why?", 5)) == 1


def test_follow_ups_use_the_question_and_answer_before():
    history = [{"role": "user", "content": "What is the return period for furniture?"},
               {"role": "assistant", "content": "Furniture can be returned within **30 days**. [1]"}]
    assert follow_up("What about electronics?", history) == "What is the return period for electronics?"
    history = [{"role": "user", "content": "Who runs it?"}, {"role": "assistant", "content": "**Priya Nair** does. [1]"}]
    assert follow_up("Where does their team work?", history) == "Where does Priya Nair team work?"
    assert follow_up("What is RAG?", []) == "What is RAG?"


@pytest.mark.parametrize("question, expected", [
    ("Which region sold the most units in Q1 2026?", "South"),
    ("How many units were sold in February 2026?", "64"),
    ("Which product generated the most revenue?", "Laptop"),
    ("How many Enterprise customers do we have?", "4"),
    ("How many orders were placed in January 2026?", "12"),
    ("What was the on-time rate in the East region?", "88"),
    ("Which region had the fewest complaints?", "North"),
    ("Which month had the most units?", "2026-01"),
])
async def test_table_questions(samples, question, expected):
    _, short, sentences = await tables.answer(question, await load_datasets())
    assert expected in short and expected in " ".join(sentences)


@pytest.mark.parametrize("question", [
    "Which region sold the most units in 2023?", "How many units were returned in the North?",
    "Which employee sold the most units?", "What is the profit on laptops?", "What is the phone number of Helix Computing?",
    "What is the salary of the North region manager?", "Why did the East region perform poorly?",
])
async def test_tables_are_not_used_when_they_do_not_cover_the_question(samples, question):
    assert await tables.answer(question, await load_datasets()) is None


async def test_values_from_a_question_cannot_change_the_sql(samples):
    question = "What are the details of order 1001'; DROP TABLE sales_dataset; --"
    await tables.answer(question, await load_datasets())
    assert "sales_dataset" in {d["table"] for d in await load_datasets()}
    assert (await tables.answer("How many units were sold?", await load_datasets()))[1] == "239"


@pytest.fixture
def reader(monkeypatch):
    """Replaces the two models: `answers` maps a word in the question to the text to find."""
    answers: dict[str, str] = {}

    class Models:
        async def read(self, question: str, text: str) -> Span:
            for word, answer in answers.items():
                if word in question.lower() and answer in text:
                    return Span(text.index(answer), text.index(answer) + len(answer), 5.0)
            return Span(0, 1, -8.0)

        def word_rank(self, word: str) -> int | None:
            return None if word.lower() in ("furnitur", "retrun", "furniturs") else 1

    monkeypatch.setattr(engine, "models", Models())
    return answers


async def run(question: str, **options) -> dict:
    catalog = await build_catalog({"sources": ["documents", "database"]} | options)
    return await engine.run_fast(RunContext("test", Limits()), {"question": question, "history": [], "catalog": catalog} | options)


async def test_answers_are_quoted_from_both_kinds_of_source(samples, reader):
    reader["manages"] = "Daniel Okafor"
    result = await run("Which region sold the most units in Q1 2026, and who manages that region?")
    assert result["status"] == "completed"
    assert "**South**" in result["answer"] and "**Daniel Okafor** manages the South region" in result["answer"]
    assert result["verification"]["claims_checked"] == result["verification"]["claims_supported"] == 2
    assert [t["source"] for t in result["tasks"]] == ["database", "documents"]


async def test_no_answer_when_nothing_states_it(samples, reader):
    result = await run("Who won the 1998 World Cup final?")
    assert result["status"] == "insufficient" and result["answer"] == engine.NOT_FOUND
    assert not result["verification"]["citations"]


async def test_an_answer_about_something_else_is_refused(samples, reader):
    reader["groceries"], reader["pune"] = "30 days", "Priya Nair"
    assert (await run("What is the return period for groceries?"))["status"] == "insufficient"
    assert (await run("Who manages the team in Pune?"))["status"] == "insufficient"


async def test_typing_mistakes_are_corrected_from_the_files(samples, reader):
    assert await engine._correct_spelling("retrun of furnitur", [], None) == "return of furniture"


def test_the_fast_engine_names_its_own_models():
    assert settings.engine == "full"
    from app.core.config import Settings
    fast = Settings(engine="fast")
    assert fast.llm_model == "roberta-base-squad2" and fast.embedding_dim == 768
