"""Web-search adapters. Results are *leads* to sources, never evidence by themselves: a snippet is
stored with reliability 0.30 unless the page it points to is fetched and the claim is found in it."""

from __future__ import annotations

from decimal import Decimal

import httpx

from app.integrations.base import ProviderResult, SearchHit, UsageInfo

TIMEOUT = httpx.Timeout(25.0, connect=8.0)
TAVILY_CREDIT_USD = Decimal("0.008")


class TavilySearch:
    key = "tavily"

    def __init__(self, cfg: dict[str, str]):
        self.api_key = cfg["api_key"]

    def search(self, query: str, *, max_results: int = 6, topic: str = "general") -> ProviderResult[list[SearchHit]]:
        try:
            resp = httpx.post(
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"query": query, "max_results": max_results, "search_depth": "basic", "topic": topic},
                timeout=TIMEOUT,
            )
        except httpx.HTTPError as exc:
            return ProviderResult(False, self.key, error=f"Tavily request failed: {type(exc).__name__}", retryable=True)
        usage = UsageInfo("search", {"credits": 1, "query": query[:200]}, TAVILY_CREDIT_USD, cost_is_estimate=True)
        if resp.status_code != 200:
            return ProviderResult(False, self.key, error=f"Tavily returned HTTP {resp.status_code}",
                                  retryable=resp.status_code >= 500 or resp.status_code == 429, usage=usage)
        hits = [
            SearchHit(url=r.get("url", ""), title=r.get("title") or "", snippet=(r.get("content") or "")[:2000],
                      published_at=r.get("published_date"))
            for r in resp.json().get("results", [])
            if r.get("url", "").startswith(("http://", "https://"))
        ]
        return ProviderResult(True, self.key, data=hits, usage=usage)


class SearxngSearch:
    key = "searxng"

    def __init__(self, cfg: dict[str, str]):
        self.base = cfg["base_url"].rstrip("/")

    def search(self, query: str, *, max_results: int = 6, topic: str = "general") -> ProviderResult[list[SearchHit]]:
        params = {"q": query, "format": "json"}
        if topic == "news":
            params["categories"] = "news"
        try:
            resp = httpx.get(f"{self.base}/search", params=params, timeout=TIMEOUT)
        except httpx.HTTPError as exc:
            return ProviderResult(False, self.key, error=f"SearXNG request failed: {type(exc).__name__}", retryable=True)
        usage = UsageInfo("search", {"requests": 1, "query": query[:200]}, Decimal("0"), cost_is_estimate=False)
        if resp.status_code != 200:
            return ProviderResult(False, self.key, error=f"SearXNG returned HTTP {resp.status_code}", usage=usage)
        try:
            results = resp.json().get("results", [])
        except ValueError:
            return ProviderResult(False, self.key, error="SearXNG did not return JSON", usage=usage)
        hits = [
            SearchHit(url=r.get("url", ""), title=r.get("title") or "", snippet=(r.get("content") or "")[:2000],
                      published_at=r.get("publishedDate"))
            for r in results[:max_results]
            if r.get("url", "").startswith(("http://", "https://"))
        ]
        return ProviderResult(True, self.key, data=hits, usage=usage)


SEARCH_ADAPTERS = {"tavily": TavilySearch, "searxng": SearxngSearch}
