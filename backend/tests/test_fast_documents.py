"""Questions about a whole file or a section of it, for resumes in several layouts."""
import io
from datetime import UTC, datetime

import pytest

from app.fast import documents, engine
from app.fast.documents import File, _sections, about_person, section_lines, understand
from app.ingestion.extract import extract

OUTLINE = """Asha Rao
asha@example.com | +91 90000 00000 | github.com/asharao
PROFILE
Student who builds web applications.
PROJECTS
Crop Doctor
• Finds plant diseases in photos of leaves
Quiz Game
• Made with React
TECHNICAL SKILLS
Python, SQL
EDUCATION
Savitri College, Pune
INTERNSHIP
Zenlytic Systems"""
INLINE = "Imran Shaikh\nSkills: Java, MySQL\nEducation: Orchid College\nProjects: Library app, Quiz game"


def file(text: str, name: str = "asha_resume.,.pdf") -> File:
    lines = [(line, None) for line in text.split("\n")]
    return File("id", name, datetime.now(UTC), lines, _sections(lines))


def lines(question: str, *files: File) -> list[str]:
    request = understand(question, list(files))
    return [line for _, section in request.sections for line in section_lines(section)]


@pytest.mark.parametrize("question", ["explain about asha resume", "Explain this resume", "tell me about Asha",
                                      "summarize the file", "what is in this document?"])
def test_a_whole_file(question):
    assert understand(question, [file(OUTLINE)]).kind == "file"


@pytest.mark.parametrize("question, expected", [
    ("what are the projects in list", ["Crop Doctor", "Finds plant diseases in photos of leaves", "Quiz Game",
                                       "Made with React"]),
    ("list Asha's skills", ["Python, SQL"]), ("which tech stack is mentioned", ["Python, SQL"]),
    ("where did asha study?", ["Savitri College, Pune"]), ("Where did Asha do an internship?", ["Zenlytic Systems"]),
    ("what is her phone number", ["+91 90000 00000"]), ("What is Asha's email?", ["asha@example.com"]),
])
def test_sections(question, expected):
    assert lines(question, file(OUTLINE)) == expected


def test_labels_on_the_same_line():
    imran = file(INLINE, "cv.txt")
    assert lines("what are the projects", imran) == ["Library app, Quiz game"]
    assert understand("what are the hobbies", [imran]).kind == "missing"


@pytest.mark.parametrize("question", ["How many projects are there?", "Who manages the South region?",
                                      "What is Asha's favourite movie?", "When did the project start?"])
def test_precise_questions_are_left_to_the_reader(question):
    assert understand(question, [file(OUTLINE)]) is None


def test_numbers_of_other_files_are_not_phone_numbers():
    orders = file("order id | date | units\n1001 2026-01-03 | 12\n1002 2026-01-04 | 9", "orders.csv")
    assert understand("what is his phone number", [file(INLINE, "cv.txt"), orders]) is None
    assert understand("what is the phone number", [file("Shop\nOrder 1001 2026-01-03", "asha.txt"), orders]) is None


def test_people_are_not_searched_on_the_web():
    files = [file(OUTLINE), file("Pump manual\nClean the filter every two weeks.", "manual.txt")]
    assert about_person("where was Asha born?", files) and about_person("what is his CGPA", files)
    assert not about_person("What is LangGraph?", files) and not about_person("what is his CGPA", files[1:])


def test_two_columns_are_read_one_after_the_other():
    canvas = pytest.importorskip("reportlab.pdfgen.canvas")
    out = io.BytesIO()
    page = canvas.Canvas(out)
    page.drawString(40, 800, "A headline that goes over both of the columns of this page, from left to right")
    for n in range(12):
        page.drawString(40, 760 - 15 * n, f"left column text number {n}")
        page.drawString(350, 753 - 15 * n, f"right side text {n}")
    page.save()
    text = extract("pdf", out.getvalue()).pages[0][1]
    assert text.startswith("A headline that goes over both of the columns of this page, from left to right\nleft")
    assert text.index("left column text number 11") < text.index("right side text 0")
    assert len(text.split("\n")) == 25


async def test_overview_of_a_table_and_missing_sections(samples, monkeypatch):
    from app.tools.database_query import load_datasets

    async def first(sentences, count, query=""):
        return list(range(min(count, len(sentences))))
    monkeypatch.setattr(documents, "central_sentences", first)
    datasets, files = await load_datasets(), await documents.load(None)
    request = understand("explain about that sales file", files)
    assert request.file.name == "sales_dataset.pdf"
    statements = await documents.overview(request.file, datasets)
    assert any("**239**" in text for text, _ in statements) and any("South **71**" in text for text, _ in statements)
    assert all(engine._supported(text, item) for text, item in statements)


def test_unusual_headings():
    text = "Vikram Joshi\nMajor Projects Undertaken (2)\nSolar tracker\nWeather app\nSKILLS\nC++, Arduino"
    assert lines("explain all projects", file(text, "vikram_resume.pdf")) == ["Solar tracker", "Weather app"]


def test_headings_with_a_space_between_all_letters():
    text = ("Vikram Joshi\nP R O J E C T S\nSolar tracker\n"
            "T E C H N I C A L S K I L L S\nC++, Arduino\nW O R K\u00a0\u00a0H I S T O R Y\nZenlytic")
    vikram = file(extract("txt", text.encode()).pages[0][1], "vikram_resume.pdf")
    assert [s.title for s in vikram.sections] == ["", "PROJECTS", "TECHNICAL SKILLS", "WORK HISTORY"]
    assert lines("explain all projects", vikram) == ["Solar tracker"]
    assert lines("what are the technical skills", vikram) == ["C++, Arduino"]


def test_a_name_in_capitals_is_kept():
    vikram = file("VIKRAM JOSHI\nPROJECTS\nSolar tracker\nSKILLS\nArduino", "cv.pdf")
    assert [s.text for s in vikram.sections] == ["VIKRAM JOSHI", "PROJECTS\nSolar tracker", "SKILLS\nArduino"]
