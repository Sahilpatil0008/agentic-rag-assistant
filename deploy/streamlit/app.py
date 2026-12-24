"""Streamlit page for the research assistant. It talks to the same backend as the React app."""
import json
import re

import httpx
import streamlit as st
from services import API, Services

st.set_page_config(page_title="Agentic RAG Research Assistant", page_icon=":material/travel_explore:", layout="wide")

EXAMPLES = ["What is the return period for furniture?",
            "Which region sold the most units in Q1 2026, and who manages that region?",
            "Which region has the most customers?"]
SOURCES = {"documents": "Documents", "database": "Data tables", "web": "Web search"}
STATUS = {"completed": ("success", "Answered"), "partial": ("warning", "Partly answered"),
          "insufficient": ("warning", "Not enough evidence"), "failed": ("error", "Failed"),
          "cancelled": ("info", "Stopped"), "interrupted": ("error", "Interrupted")}
FINISHED = set(STATUS)


@st.cache_resource(show_spinner=False)
def client() -> httpx.Client:
    return httpx.Client(base_url=API, timeout=60)


@st.cache_resource(show_spinner="Starting. The first visit downloads the models and takes a few minutes.",
                   validate=Services.alive)
def services() -> Services:
    return Services()


def call(method: str, path: str, **kwargs):
    """Call the backend and turn its error messages into something a visitor can read."""
    response = client().request(method, path, **kwargs)
    if response.is_error:
        try:
            detail = response.json()["detail"]
        except (ValueError, KeyError):
            detail = f"The server answered {response.status_code}."
        raise RuntimeError(detail if isinstance(detail, str) else "Check the question and try again.")
    return response.json() if response.content else None


def safe(text: str) -> str:
    """Answers quote files and web pages: show no remote images, and no formulas where there are dollar signs."""
    return re.sub(r"!(?=\[)", "", text).replace("$", r"\$")


def visible_documents(sample_ids: set[str]) -> list[dict]:
    """The sample files and this visitor's own uploads. Other visitors' files are neither shown nor searched."""
    allowed = sample_ids | set(st.session_state.uploads)
    return [d for d in call("GET", "/api/documents") if d["id"] in allowed]


def follow(run_id: str) -> None:
    """Show each step as the backend reports it, until the run ends."""
    with st.status("Starting", expanded=True) as box:
        answer, text = st.empty(), ""
        with client().stream("GET", f"/api/research/{run_id}/stream", timeout=None) as response:
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                event = json.loads(line[5:])
                if event["type"] == "step":
                    box.update(label=event["action"])
                    if event["status"] != "running":
                        box.markdown(f"{event['step']}. {safe(event['action'])}")
                elif event["type"] == "token":
                    text += event["text"]
                    answer.markdown(safe(text))
                elif event["type"] == "done":
                    break
        box.update(label="Finished", state="complete", expanded=False)


def show_evidence(items: list[dict]) -> None:
    for item in items:
        page = f", page {item['page_number']}" if item["page_number"] else ""
        with st.expander(f"[{item['citation_number']}] {safe(item['source_name'])}{page}"):
            if item["source_type"] == "web":
                st.link_button("Open the page", item["source_ref"])
            st.caption(f"{SOURCES.get(item['source_type'] + 's', SOURCES.get(item['source_type'], 'Document'))}. "
                       f"Relevance {item['retrieval_score']:.0%}, evidence grade {item['evidence_grade']:.0%}")
            st.code(item["text"], language=None, wrap_lines=True)


def show_run(run: dict) -> None:
    kind, label = STATUS.get(run["status"], ("info", run["status"]))
    st.subheader(safe(run["question"]))
    st.badge(label, color={"success": "green", "warning": "orange", "error": "red", "info": "gray"}[kind])
    if run["error"]:
        st.error(run["error"])
    if run["answer"]:
        st.markdown(safe(run["answer"]))
    check, usage = run["verification"], run["usage"] or {}
    if check.get("claims_checked"):
        st.caption(f"{check['claims_supported']} of {check['claims_checked']} claims match their cited source")
    cited = [e for e in run["evidence"] if e["cited"]]
    if cited:
        st.markdown("**Sources cited**")
        show_evidence(cited)
    if run["status"] in ("failed", "interrupted", "cancelled"):
        return
    columns = st.columns(4)
    columns[0].metric("Time", f"{run['duration_ms'] / 1000:.0f} s")
    columns[1].metric("Searches", run["tool_calls"])
    columns[2].metric("Retries", run["retries"])
    columns[3].metric("Tokens", f"{usage.get('input_tokens', 0) + usage.get('output_tokens', 0):,}")
    with st.expander("How the answer was found"):
        st.dataframe([{"Step": t["step"], "Action": t["action"], "Detail": t["detail"],
                       "Seconds": round(t["duration_ms"] / 1000, 1)} for t in run["trace"]],
                     hide_index=True, width="stretch")
    st.download_button("Download report", client().get(f"/api/research/{run['id']}/export").text,
                       file_name="research-report.md", mime="text/markdown")


def ask_page(sample_ids: set[str]) -> None:
    st.title("Agentic RAG Research Assistant")
    st.write("Ask about the sample files or your own. This demo runs a heavily compressed model that makes mistakes, "
             "so check answers against the cited sources.")
    example = st.pills("Examples", EXAMPLES, label_visibility="collapsed")
    with st.form("ask", border=False):
        question = st.text_area("Question", value=example or "", max_chars=2000, height=90)
        sources = st.multiselect("Search in", list(SOURCES), default=["documents", "database"],
                                 format_func=SOURCES.get)
        asked = st.form_submit_button("Research", type="primary")
    if asked:
        documents = visible_documents(sample_ids)
        options = {"sources": sources, "document_ids": [d["id"] for d in documents],
                   "datasets": [t["table_name"] for d in documents for t in d["datasets"]]}
        if len(question.strip()) < 3 or not sources:
            st.warning("Enter a question and choose at least one source.")
        else:
            run = call("POST", "/api/research", json={"question": question, "options": options})
            st.session_state.runs.insert(0, run["run_id"])
            st.session_state.open = run["run_id"]
    if run_id := st.session_state.open:
        run = call("GET", f"/api/research/{run_id}")
        if run["status"] not in FINISHED:
            stop = st.empty()
            if stop.button("Stop"):
                call("POST", f"/api/research/{run_id}/cancel")
            else:
                follow(run_id)
            stop.empty()
            run = call("GET", f"/api/research/{run_id}")
        show_run(run)


def files_page(sample_ids: set[str]) -> None:
    st.title("Files")
    st.write("PDF, DOCX, TXT or CSV, up to 10 MB. Other visitors cannot see or search your uploads in this page, but "
             "this is a public demo without a login. Do not upload confidential files.")
    with st.form("upload", clear_on_submit=True, border=False):
        files = st.file_uploader("Upload files", type=["pdf", "docx", "txt", "csv"], accept_multiple_files=True)
        if st.form_submit_button("Add files", type="primary"):
            for file in files:
                try:
                    document = call("POST", "/api/documents/upload", files={"file": (file.name, file.getvalue())})
                    # A duplicate may belong to someone else, so it can be searched here but not deleted.
                    st.session_state.uploads.setdefault(document["id"], not document["duplicate"])
                except RuntimeError as error:
                    st.error(f"{file.name}: {error}")

    @st.fragment(run_every=2 if any(d["status"] not in ("indexed", "failed")
                                    for d in visible_documents(sample_ids)) else None)
    def listing() -> None:
        for document in visible_documents(sample_ids):
            name, state, action = st.columns([5, 3, 1], vertical_alignment="center")
            name.text(document["filename"])
            state.caption({"indexed": f"Passages: {document['chunk_count']}", "failed": document["error"]}.get(
                document["status"], "Reading"))
            if st.session_state.uploads.get(document["id"]) and document["id"] not in sample_ids \
                    and action.button("Delete", key=document["id"]):
                call("DELETE", f"/api/documents/{document['id']}")
                del st.session_state.uploads[document["id"]]
                st.rerun()

    listing()


def history_page(_sample_ids: set[str]) -> None:
    st.title("History")
    st.write("Questions from this visit. They disappear when you close or reload the page.")
    if not st.session_state.runs:
        st.info("No questions yet.")
    for run_id in st.session_state.runs:
        run = call("GET", f"/api/research/{run_id}")
        with st.expander(f"{STATUS.get(run['status'], ('', 'Running'))[1]}: {safe(run['question'])}"):
            st.markdown(safe(run["answer"] or run["error"] or "Still running. Open the Ask page to follow it."))


def main() -> None:
    st.session_state.setdefault("runs", [])
    st.session_state.setdefault("uploads", {})
    st.session_state.setdefault("open", None)
    try:
        sample_ids = services().sample_ids
        page = st.sidebar.radio("Page", ["Ask", "Files", "History"], label_visibility="collapsed")
        st.sidebar.caption("Runs Qwen3 4B (compressed) on this server. No API key. An answer takes a few minutes, and "
                           "one question runs at a time, so you may have to wait for another visitor.")
        {"Ask": ask_page, "Files": files_page, "History": history_page}[page](sample_ids)
    except (RuntimeError, httpx.HTTPError) as error:
        st.error(str(error) or "The research backend did not answer. Reload the page.")


main()
