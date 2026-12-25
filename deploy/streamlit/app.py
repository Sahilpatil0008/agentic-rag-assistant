"""Runs the research assistant's own web page inside Streamlit.

`ui/` holds the React app, built with `npm run build:streamlit` in `frontend/`. It is shown as a Streamlit component
that fills the window. The page cannot reach the backend by itself, so it hands its requests to this script, and gets
the answers back as arguments of the component.
"""
import re
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from services import Gateway, Services

UI = Path(__file__).parent / "ui"
ROOT = Path(__file__).resolve().parents[2]
st.set_page_config(page_title="Agentic RAG Research Assistant", page_icon=str(UI / "favicon.svg"), layout="wide",
                   initial_sidebar_state="collapsed")
st.html("""<style>
  header[data-testid="stHeader"], [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] {display: none;}
  [data-testid="stMainBlockContainer"] {padding: 0; max-width: none;}
  [data-testid="stVerticalBlock"] {gap: 0;}
  [data-testid="stApp"] {overflow: hidden;}
  iframe[title="app.research_assistant"], iframe[title="research_assistant"] {display: block; width: 100%;
    height: 100vh; height: 100dvh;}
  [data-testid="stAlert"], [data-testid="stSpinner"] {margin: 20vh auto; max-width: 34rem;}
</style>""")
page = components.declare_component("research_assistant", path=str(UI))


def version() -> str:
    """Changes when an update changes the backend. Streamlit loads new code into the running app without a restart, so
    without this the backend process would keep answering with the old code."""
    files = [*sorted((ROOT / "backend" / "app").rglob("*.py")), Path(__file__).parent / "services.py"]
    return str([(f.stat().st_mtime_ns, f.stat().st_size) for f in files])


@st.cache_resource(show_spinner="Starting the research assistant. After an update this takes about a minute.",
                   validate=Services.alive, max_entries=1)
def backend(version: str) -> Services:
    return Services()


def services() -> Services:
    return backend(version())


def answer(value: dict | None) -> list[dict]:
    """Answer the requests in the component's value. Each one is carried out once, even if it is sent again."""
    done: dict[str, dict] = st.session_state.setdefault("done", {})
    if not isinstance(value, dict) or not re.fullmatch(r"[0-9a-f]{32}", str(value.get("visitor"))):
        return []
    gateway = Gateway(services(), value["visitor"])
    requests = value.get("requests", [])[:50]
    for request in requests:
        if request["id"] not in done:
            done[request["id"]] = gateway.handle(request)
    waiting = {r["id"] for r in requests}
    for old in [k for k in done if k not in waiting][:-200]:
        del done[old]
    return [{"id": i} | done[i] for i in waiting]


try:
    services()
    page(replies=answer(st.session_state.get("ui")), key="ui", default=None)
except RuntimeError as error:
    print(error, flush=True)
    st.error("The research assistant could not start. Reload the page in a minute. Details are in the app's log.")
