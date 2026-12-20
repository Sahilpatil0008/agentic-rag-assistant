"""Web Search Tool: Tavily Search API integration.

Requires TAVILY_API_KEY. Without a key, raises a clear configuration error
(no fake web results are ever returned).
"""
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)


def web_search(query: str, max_results: int = 5) -> list[dict]:
    if not settings.tavily_api_key:
        raise RuntimeError(
            "Tavily API key is not configured (set TAVILY_API_KEY). "
            "Web search is unavailable; document and database sources remain active."
        )
    from tavily import TavilyClient
    client = TavilyClient(api_key=settings.tavily_api_key)
    resp = client.search(query=query, max_results=max_results, include_answer=False)
    evidence = []
    for r in resp.get("results", []):
        evidence.append({
            "source_type": "web",
            "source_name": r.get("title", r.get("url", "")),
            "source_ref": r.get("url", ""),
            "page_number": None,
            "text": r.get("content", "")[:2000],
            "retrieval_score": round(float(r.get("score", 0.5)), 4),
        })
    logger.info(f"web_search: query='{query[:60]}' results={len(evidence)}")
    return evidence
