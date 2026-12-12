"""Real, minimal health checks for each provider.

Each check performs one genuine API call and reports exactly what happened. Nothing here returns
success unless the provider responded successfully.
"""

from decimal import Decimal
from urllib.parse import urlsplit

import anthropic
import httpx
import openai

from app.integrations.base import HealthResult, UsageInfo, timed
from app.integrations.providers.llm import OPENAI_DEFAULT_MODEL

TIMEOUT = httpx.Timeout(15.0, connect=5.0)


def _http_error(provider: str, exc: Exception) -> HealthResult:
    if isinstance(exc, httpx.TimeoutException):
        return HealthResult(False, f"{provider} did not respond within the timeout")
    if isinstance(exc, httpx.ConnectError):
        return HealthResult(False, f"Could not connect to {provider}: {exc}")
    return HealthResult(False, f"{provider} request failed: {exc}")


def _status_error(provider: str, resp: httpx.Response) -> HealthResult:
    body = resp.text[:300]
    hints = {
        401: "credentials were rejected",
        403: "access denied — the key may lack permission or the plan may not include this endpoint",
        429: "rate limited or quota exhausted",
    }
    hint = hints.get(resp.status_code, "unexpected response")
    return HealthResult(False, f"{provider} returned HTTP {resp.status_code}: {hint}", {"body": body})


# ---------------------------------------------------------------- Anthropic
def check_anthropic(cfg: dict[str, str]) -> HealthResult:
    def run() -> HealthResult:
        client = anthropic.Anthropic(api_key=cfg["api_key"], max_retries=0, timeout=15.0)
        model = cfg.get("model") or "claude-opus-5-5"
        try:
            info = client.models.retrieve(model)
        except anthropic.AuthenticationError:
            return HealthResult(False, "Anthropic rejected the API key")
        except anthropic.PermissionDeniedError:
            return HealthResult(False, "API key lacks permission for the Models API")
        except anthropic.NotFoundError:
            return HealthResult(False, f"Model '{model}' is not available to this API key")
        except anthropic.RateLimitError:
            return HealthResult(False, "Anthropic rate limit reached — try again shortly")
        except anthropic.APIStatusError as exc:
            return HealthResult(False, f"Anthropic API error (HTTP {exc.status_code})")
        except anthropic.APIConnectionError:
            return HealthResult(False, "Could not reach the Anthropic API")
        return HealthResult(
            True,
            f"API key valid; model {info.id} is available",
            {"model": info.id, "display_name": getattr(info, "display_name", None)},
            usage=UsageInfo("health_check", {"requests": 1}, Decimal("0"), cost_is_estimate=False),
        )

    return timed(run)


# ---------------------------------------------------------------- OpenAI-compatible
def check_openai(cfg: dict[str, str]) -> HealthResult:
    def run() -> HealthResult:
        base_url = (cfg.get("base_url") or "").strip() or None
        if base_url and not _validate_base_url(base_url):
            return HealthResult(False, "Base URL must start with http:// or https://")
        client = openai.OpenAI(api_key=cfg["api_key"], base_url=base_url, max_retries=0, timeout=15.0)
        model = (cfg.get("model") or OPENAI_DEFAULT_MODEL).strip()
        try:
            info = client.models.retrieve(model)
        except openai.AuthenticationError as exc:
            detail = ""
            if isinstance(exc.body, dict):
                err = exc.body.get("error", exc.body)
                detail = f" ({err.get('message', '')[:160]})" if isinstance(err, dict) else ""
            return HealthResult(False, f"The provider rejected the API key{detail}")
        except openai.PermissionDeniedError:
            return HealthResult(False, "API key lacks permission for the Models endpoint")
        except openai.NotFoundError:
            return HealthResult(False, f"Model '{model}' is not available to this API key")
        except openai.RateLimitError:
            return HealthResult(False, "Rate limit or quota reached — check the account's billing/credits")
        except openai.APIStatusError as exc:
            return HealthResult(False, f"Provider API error (HTTP {exc.status_code})")
        except openai.APIConnectionError:
            return HealthResult(False, "Could not reach the API endpoint")
        return HealthResult(
            True,
            f"API key valid; model {info.id} is available. (This check uses no tokens; it cannot confirm "
            "remaining credit.)",
            {"model": info.id},
            usage=UsageInfo("health_check", {"requests": 1}, Decimal("0"), cost_is_estimate=False),
        )

    return timed(run)


# ---------------------------------------------------------------- Tavily
def check_tavily(cfg: dict[str, str]) -> HealthResult:
    def run() -> HealthResult:
        try:
            resp = httpx.post(
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {cfg['api_key']}"},
                json={"query": "SOC 2 compliance", "max_results": 1, "search_depth": "basic"},
                timeout=TIMEOUT,
            )
        except httpx.HTTPError as exc:
            return _http_error("Tavily", exc)
        if resp.status_code != 200:
            return _status_error("Tavily", resp)
        n = len(resp.json().get("results", []))
        return HealthResult(
            True,
            f"Tavily search succeeded ({n} result returned)",
            usage=UsageInfo("health_check", {"credits": 1}, Decimal("0.008"), cost_is_estimate=True),
        )

    return timed(run)


# ---------------------------------------------------------------- SearXNG
def _validate_base_url(url: str) -> str | None:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return None
    return url.rstrip("/")


def check_searxng(cfg: dict[str, str]) -> HealthResult:
    def run() -> HealthResult:
        base = _validate_base_url(cfg.get("base_url", ""))
        if not base:
            return HealthResult(False, "Instance URL must start with http:// or https://")
        try:
            resp = httpx.get(f"{base}/search", params={"q": "SOC 2", "format": "json"}, timeout=TIMEOUT)
        except httpx.HTTPError as exc:
            return _http_error("SearXNG", exc)
        if resp.status_code == 403:
            return HealthResult(False, "SearXNG refused JSON output — enable `json` under search.formats in settings.yml")
        if resp.status_code != 200:
            return _status_error("SearXNG", resp)
        try:
            n = len(resp.json().get("results", []))
        except ValueError:
            return HealthResult(False, "SearXNG did not return JSON — check the instance URL and formats setting")
        return HealthResult(True, f"SearXNG responded with {n} results", usage=UsageInfo("health_check", {"requests": 1}, Decimal("0"), False))

    return timed(run)


# ---------------------------------------------------------------- Hunter
def check_hunter(cfg: dict[str, str]) -> HealthResult:
    def run() -> HealthResult:
        try:
            resp = httpx.get("https://api.hunter.io/v2/account", params={"api_key": cfg["api_key"]}, timeout=TIMEOUT)
        except httpx.HTTPError as exc:
            return _http_error("Hunter", exc)
        if resp.status_code != 200:
            return _status_error("Hunter", resp)
        data = resp.json().get("data", {})
        details = {"plan": data.get("plan_name"), "requests": data.get("requests")}
        return HealthResult(True, f"Hunter key valid (plan: {data.get('plan_name') or 'unknown'})", details,
                            usage=UsageInfo("health_check", {"requests": 1}, Decimal("0"), False))

    return timed(run)


# ---------------------------------------------------------------- Apollo
def check_apollo(cfg: dict[str, str]) -> HealthResult:
    def run() -> HealthResult:
        try:
            resp = httpx.get(
                "https://api.apollo.io/api/v1/auth/health",
                headers={"x-api-key": cfg["api_key"], "Cache-Control": "no-cache"},
                timeout=TIMEOUT,
            )
        except httpx.HTTPError as exc:
            return _http_error("Apollo", exc)
        if resp.status_code != 200:
            return _status_error("Apollo", resp)
        body = resp.json()
        if not body.get("is_logged_in", False):
            return HealthResult(False, "Apollo responded but did not accept the API key", {"body": body})
        return HealthResult(True, "Apollo key accepted. Endpoint access depends on your Apollo plan.",
                            usage=UsageInfo("health_check", {"requests": 1}, Decimal("0"), False))

    return timed(run)
