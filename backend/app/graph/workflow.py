"""Assembly of the research graph.

classifier -> [planner -> decomposer] -> router -> retriever -> grader -> (rewriter -> router | router | aggregator)
-> generator -> verifier
"""
from langgraph.graph import END, START, StateGraph

from app.graph import nodes
from app.graph.state import ResearchState
from app.services.run_context import RunContext

RECURSION_LIMIT = 250


def _route(state: ResearchState) -> str:
    return state["route"]


def build_workflow(checkpointer=None):
    g = StateGraph(ResearchState, context_schema=RunContext)
    for name in ("classifier", "planner", "decomposer", "router", "document_retriever", "web_retriever",
                 "database_retriever", "grader", "rewriter", "aggregator", "generator", "verifier"):
        g.add_node(name, getattr(nodes, name))
    g.add_edge(START, "classifier")
    g.add_conditional_edges("classifier", _route, {"planner": "planner", "router": "router"})
    g.add_edge("planner", "decomposer")
    g.add_edge("decomposer", "router")
    g.add_conditional_edges("router", _route, {"documents": "document_retriever", "web": "web_retriever",
                                               "database": "database_retriever", "router": "router",
                                               "aggregator": "aggregator"})
    for retriever in ("document_retriever", "web_retriever", "database_retriever"):
        g.add_edge(retriever, "grader")
    g.add_conditional_edges("grader", _route, {"rewriter": "rewriter", "router": "router"})
    g.add_edge("rewriter", "router")
    g.add_edge("aggregator", "generator")
    g.add_conditional_edges("generator", _route, {"verifier": "verifier", "end": END})
    g.add_edge("verifier", END)
    return g.compile(checkpointer=checkpointer)
