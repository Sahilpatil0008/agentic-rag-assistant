"""Web Search Tool. Needs no API key.

Providers, tried in order until one returns results:
1. SearXNG, if SEARXNG_URL points at a self-hosted instance (recommended for regular use)
2. DuckDuckGo's HTML results page (unofficial, may be rate limited)
3. Wikipedia's public search API
4. Bing's results as an RSS feed

For news, the feeds of Google News and Bing News are read together with DuckDuckGo.

The top pages are then downloaded and reduced to the passages closest to the query.
"""
import asyncio
import ipaddress
import re
import socket
import xml.etree.ElementTree as ElementTree
from datetime import date, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.core.config import settings
from app.core.errors import ToolError
from app.core.logging import get_logger
from app.ingestion.chunk import chunk_text
from app.retrieval.nlp import content_tokens
from app.retrieval.reranker import reranker
from app.retrieval.search import similarity_to_relevance, term_coverage
from app.services.llm import ollama

logger = get_logger(__name__)
USER_AGENT = "Mozilla/5.0 (compatible; LocalResearchAssistant/1.0)"
MAX_PAGE_BYTES = 2_000_000
_transport: httpx.AsyncBaseTransport | None = None  # replaced in tests


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=settings.web_timeout_s, headers={"User-Agent": USER_AGENT},
                             follow_redirects=False, transport=_transport)


async def _searxng(client: httpx.AsyncClient, query: str) -> list[dict]:
    res = await client.get(settings.searxng_url.rstrip("/") + "/search", params={"q": query, "format": "json"})
    res.raise_for_status()
    return [{"url": r["url"], "title": r.get("title", ""), "snippet": r.get("content", ""),
             "published": r.get("publishedDate")} for r in res.json().get("results", [])]


async def _duckduckgo(client: httpx.AsyncClient, query: str) -> list[dict]:
    res = await client.post("https://html.duckduckgo.com/html/", data={"q": query})
    if res.status_code != 200:
        raise ToolError(f"DuckDuckGo answered {res.status_code}")
    results = []
    for item in BeautifulSoup(res.text, "html.parser").select("div.result:not(.result--ad)"):
        link = item.select_one("a.result__a")
        if not link:
            continue
        url = urljoin("https://duckduckgo.com", link.get("href", ""))
        if "uddg=" in url:
            url = parse_qs(urlparse(url).query)["uddg"][0]
        snippet = item.select_one(".result__snippet")
        results.append({"url": url, "title": link.get_text(" ", strip=True),
                        "snippet": snippet.get_text(" ", strip=True) if snippet else "", "published": None})
    return results


def _feed(text: str) -> list[dict]:
    """Read an RSS feed of search results."""
    try:
        items = ElementTree.fromstring(text).iter("item")
    except ElementTree.ParseError as exc:
        raise ToolError("the feed could not be read") from exc
    results = []
    for item in items:
        fields = {child.tag.split("}")[-1].lower(): (child.text or "").strip() for child in item}
        url = fields.get("link", "")
        if "apiclick.aspx" in url:  # Bing News links to itself first
            url = parse_qs(urlparse(url).query).get("url", [url])[0]
        snippet = BeautifulSoup(fields.get("description", ""), "html.parser").get_text(" ", strip=True)
        results.append({"url": url, "title": fields.get("title", ""), "snippet": snippet,
                        "published": fields.get("pubdate") or None})
    return results


async def _bing(client: httpx.AsyncClient, query: str, path: str = "search") -> list[dict]:
    res = await client.get(f"https://www.bing.com/{path}", params={"q": query, "format": "rss"})
    res.raise_for_status()
    # The date that Bing gives for a web page is when it was last visited, not when it was written.
    return [r | {"published": r["published"] if path != "search" else None} for r in _feed(res.text)]


async def _bing_news(client: httpx.AsyncClient, query: str) -> list[dict]:
    return await _bing(client, query, "news/search")


async def _google_news(client: httpx.AsyncClient, query: str) -> list[dict]:
    res = await client.get("https://news.google.com/rss/search",
                           params={"q": query, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
    res.raise_for_status()
    # A headline with its source is all this feed gives, and its links cannot be read without a browser.
    return [r | {"snippet": r["title"]} for r in _feed(res.text)]


async def _wikipedia(client: httpx.AsyncClient, query: str) -> list[dict]:
    res = await client.get("https://en.wikipedia.org/w/api.php", params={
        "action": "query", "list": "search", "srsearch": " ".join(content_tokens(query)) or query,
        "srlimit": settings.web_max_results, "format": "json"})
    res.raise_for_status()
    return [{"url": "https://en.wikipedia.org/wiki/" + r["title"].replace(" ", "_"),
             "title": f"{r['title']} (Wikipedia)", "published": r.get("timestamp"),
             "snippet": BeautifulSoup(r.get("snippet", ""), "html.parser").get_text()}
            for r in res.json().get("query", {}).get("search", [])]


async def _is_public(url: str) -> bool:
    """Block requests to private, loopback and link-local addresses (SSRF)."""
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.port not in (None, 80, 443):
        return False
    if _transport is not None:
        return parts.hostname not in ("localhost", "127.0.0.1", "169.254.169.254")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(parts.hostname, None, type=socket.SOCK_STREAM)
    except OSError:
        return False
    return all(ipaddress.ip_address(i[4][0]).is_global for i in infos)


async def _read_page(client: httpx.AsyncClient, url: str) -> tuple[str, str | None]:
    """Download a page (size-capped, redirects re-checked) and return its main text and publication date."""
    import trafilatura
    for _ in range(4):
        if not await _is_public(url):
            return "", None
        async with client.stream("GET", url) as res:
            if res.is_redirect:
                url = urljoin(url, res.headers.get("location", ""))
                continue
            if res.status_code != 200 or "html" not in res.headers.get("content-type", ""):
                return "", None
            body = b""
            async for part in res.aiter_bytes():
                body += part
                if len(body) > MAX_PAGE_BYTES:
                    break
        html = body.decode(res.encoding or "utf-8", errors="replace")
        text = await asyncio.to_thread(trafilatura.extract, html, include_comments=False, include_tables=True)
        meta = await asyncio.to_thread(trafilatura.extract_metadata, html)
        return text or "", getattr(meta, "date", None)
    return "", None


async def _enrich(client: httpx.AsyncClient, item: dict) -> dict:
    if urlparse(item["url"]).hostname == "news.google.com":
        return item | {"passages": [item["snippet"]]}
    try:
        text, date = await _read_page(client, item["url"])
    except (httpx.HTTPError, ValueError, LookupError) as exc:
        logger.info("page skipped", extra={"url": item["url"], "error": type(exc).__name__})
        text, date = "", None
    return item | {"passages": chunk_text(text[:30_000], 900, 0)[:25] or [item["snippet"]],
                   "published": item["published"] or date}


def published_day(value: str | None) -> date | None:
    """The day in a publication date, written as in a feed or as in a page."""
    try:
        return parsedate_to_datetime(value).date() if value and "," in value else date.fromisoformat((value or "")[:10])
    except ValueError:
        return None


async def _find_news(client: httpx.AsyncClient, query: str, day: date | None) -> tuple[list[dict], list[str]]:
    """Ask the news feeds and DuckDuckGo at the same time, because any of them may refuse. Returns results, failures."""
    period = f" after:{day} before:{day + timedelta(days=2)}" if day else ""
    asked = {"Google News": _google_news(client, query + period), "Bing News": _bing_news(client, query),
             "DuckDuckGo": _duckduckgo(client, query)}
    results, failures = [], []
    for name, found in zip(asked, await asyncio.gather(*asked.values(), return_exceptions=True), strict=True):
        if isinstance(found, httpx.HTTPError | ToolError | ValueError | KeyError):
            failures.append(f"{name}: {type(found).__name__} {str(found)[:80]}".strip())
        elif isinstance(found, BaseException):
            raise found
        else:
            if day:
                found = [r for r in found if not (d := published_day(r["published"]))
                         or day <= d <= day + timedelta(days=1)]
            limit = 10 if name == "Google News" else settings.web_max_results
            results += [r | {"provider": name} for r in found if r["url"].startswith("http")][:limit]
    return results, failures


async def web_search(query: str, top_k: int, news: bool = False, day: date | None = None) -> tuple[list[dict], str]:
    """Return (evidence items, provider name). Raises ToolError if every provider fails.

    With `news` or a `day`, the news feeds are asked first."""
    async with _client() as client:
        if news or day:
            results, _ = await _find_news(client, query, day)
            if results:
                pages = await asyncio.gather(*(_enrich(client, r) for r in results))
                if ranked := await _rank(query, pages, top_k, "News"):
                    return ranked, "News"
        return await _general_search(client, query, top_k)


async def _general_search(client: httpx.AsyncClient, query: str, top_k: int) -> tuple[list[dict], str]:
    providers = [("Wikipedia", _wikipedia), ("Bing", _bing)]
    providers.insert(0, ("DuckDuckGo", _duckduckgo))
    if settings.searxng_url:
        providers.insert(0, ("SearXNG", _searxng))
    failures: list[str] = []
    for name, search in providers:
        try:
            results = [r for r in await search(client, query) if r["url"].startswith("http")]
        except (httpx.HTTPError, ToolError, ValueError, KeyError) as exc:
            failures.append(f"{name}: {type(exc).__name__} {str(exc)[:80]}".strip())
            continue
        if results:
            break
    else:
        if len(failures) == len(providers):
            raise ToolError("Web search is unreachable. " + "; ".join(failures))
        return [], "none"
    pages = await asyncio.gather(*(_enrich(client, r) for r in results[:settings.web_max_results]))
    return await _rank(query, pages, top_k, name), name


async def _rank(query: str, pages: list[dict], top_k: int, name: str) -> list[dict]:
    """The passages of the pages that are closest to the query, as evidence."""
    passages = [(p, text) for p in pages for text in p["passages"] if len(text) > 25]
    if not passages:
        return []
    qv = (await ollama.embed([query], query=True))[0]
    sims = (await ollama.embed([t for _, t in passages])) @ qv
    terms = content_tokens(query)
    blended = [0.65 * similarity_to_relevance(float(s)) + 0.35 * term_coverage(terms, t)
               for s, (_, t) in zip(sims, passages, strict=True)]
    order = sorted(range(len(passages)), key=lambda i: -blended[i])[:24]
    rerank = await reranker.score(query, [passages[i][1] for i in order])
    scored = [(max(rerank[j], 0.8 * blended[i]) if rerank else blended[i], i) for j, i in enumerate(order)]
    evidence, per_url = [], {}
    for score, i in sorted(scored, reverse=True):
        page, text = passages[i]
        if per_url.get(page["url"], 0) >= 2:
            continue
        per_url[page["url"]] = per_url.get(page["url"], 0) + 1
        evidence.append({"source_type": "web", "source_name": re.sub(r"\s+", " ", page["title"])[:200] or page["url"],
                         "source_ref": page["url"], "page_number": None, "text": text,
                         "retrieval_score": round(score, 4),
                         "meta": {"provider": page.get("provider", name), "published": page["published"],
                                  "snippet": page["snippet"][:300],
                                  "domain": urlparse(page["url"]).hostname}})
    return evidence[:top_k]
