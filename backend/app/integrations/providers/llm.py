"""Language-model adapters (ADR-0006, ADR-0016).

Both adapters expose one operation, `structured()`: a system prompt + user prompt in, a validated
Pydantic object out. The model's answer is a *proposal*; callers always re-validate it in code.
Errors are returned as explicit failures — never replaced with made-up output.
"""

from __future__ import annotations

import time
from decimal import Decimal
from typing import Any

import anthropic
import openai
from pydantic import BaseModel

from app.integrations.base import ProviderResult, UsageInfo

OPENAI_DEFAULT_MODEL = "gpt-5.4-mini"
ANTHROPIC_DEFAULT_MODEL = "claude-opus-5-5"
LLM_TIMEOUT_S = 180.0


def _price(cfg: dict[str, str], key: str) -> Decimal | None:
    raw = (cfg.get(key) or "").strip()
    if not raw:
        return None
    try:
        return Decimal(raw)
    except ArithmeticError:
        return None


def _cost(cfg: dict[str, str], input_tokens: int, output_tokens: int) -> Decimal | None:
    """Cost estimate from per-million-token prices the admin entered; None when unknown."""
    pin, pout = _price(cfg, "input_price_per_mtok"), _price(cfg, "output_price_per_mtok")
    if pin is None or pout is None:
        return None
    return (pin * input_tokens + pout * output_tokens) / Decimal(1_000_000)


class OpenAICompatibleLLM:
    """OpenAI Chat Completions with JSON-schema structured output.

    Works with OpenAI and with any service exposing the same API (set `base_url`), e.g. Google
    Gemini's OpenAI-compatible endpoint, Groq, OpenRouter or a local Ollama server.
    """

    key = "openai"

    def __init__(self, cfg: dict[str, str]):
        self.cfg = cfg
        self.model = (cfg.get("model") or OPENAI_DEFAULT_MODEL).strip()
        self.client = openai.OpenAI(
            api_key=cfg["api_key"], base_url=(cfg.get("base_url") or None), max_retries=2, timeout=LLM_TIMEOUT_S
        )

    def structured(self, *, system: str, prompt: str, schema: type[BaseModel], task: str) -> ProviderResult[Any]:
        start = time.perf_counter()
        try:
            resp = self.client.chat.completions.parse(
                model=self.model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                response_format=schema,
            )
        except openai.LengthFinishReasonError:
            return ProviderResult(False, self.key, error=f"{task}: the model ran out of output tokens")
        except openai.ContentFilterFinishReasonError:
            return ProviderResult(False, self.key, error=f"{task}: the provider's content filter stopped the answer")
        except openai.AuthenticationError as exc:
            return ProviderResult(False, self.key, error=f"{task}: the API key was rejected ({_short(exc)})")
        except openai.RateLimitError as exc:
            return ProviderResult(False, self.key, error=f"{task}: rate limit or quota reached ({_short(exc)})",
                                  retryable=True)
        except openai.APIStatusError as exc:
            return ProviderResult(False, self.key, error=f"{task}: provider error HTTP {exc.status_code} ({_short(exc)})",
                                  retryable=exc.status_code >= 500)
        except openai.APIConnectionError:
            return ProviderResult(False, self.key, error=f"{task}: could not reach the language-model API", retryable=True)
        except Exception as exc:  # e.g. the model returned JSON that does not fit the schema
            return ProviderResult(False, self.key, error=f"{task}: invalid structured output ({type(exc).__name__})")

        usage = resp.usage
        tin, tout = (usage.prompt_tokens, usage.completion_tokens) if usage else (0, 0)
        info = UsageInfo(task, {"model": self.model, "input_tokens": tin, "output_tokens": tout,
                                "latency_ms": int((time.perf_counter() - start) * 1000)},
                         _cost(self.cfg, tin, tout), cost_is_estimate=True)
        msg = resp.choices[0].message
        if msg.refusal:
            return ProviderResult(False, self.key, error=f"{task}: the model declined ({msg.refusal[:200]})", usage=info)
        if msg.parsed is None:
            return ProviderResult(False, self.key, error=f"{task}: no structured output returned", usage=info)
        return ProviderResult(True, self.key, data=msg.parsed, usage=info)


class AnthropicLLM:
    key = "anthropic"

    def __init__(self, cfg: dict[str, str]):
        self.cfg = cfg
        self.model = (cfg.get("model") or ANTHROPIC_DEFAULT_MODEL).strip()
        self.client = anthropic.Anthropic(api_key=cfg["api_key"], max_retries=2, timeout=LLM_TIMEOUT_S)

    def structured(self, *, system: str, prompt: str, schema: type[BaseModel], task: str) -> ProviderResult[Any]:
        start = time.perf_counter()
        try:
            resp = self.client.beta.messages.parse(
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_format=schema,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.AuthenticationError:
            return ProviderResult(False, self.key, error=f"{task}: Anthropic rejected the API key")
        except anthropic.RateLimitError:
            return ProviderResult(False, self.key, error=f"{task}: Anthropic rate limit reached", retryable=True)
        except anthropic.APIStatusError as exc:
            return ProviderResult(False, self.key, error=f"{task}: Anthropic API error HTTP {exc.status_code}",
                                  retryable=exc.status_code >= 500)
        except anthropic.APIConnectionError:
            return ProviderResult(False, self.key, error=f"{task}: could not reach the Anthropic API", retryable=True)
        except Exception as exc:
            return ProviderResult(False, self.key, error=f"{task}: invalid structured output ({type(exc).__name__})")

        u = resp.usage
        tin, tout = (u.input_tokens, u.output_tokens) if u else (0, 0)
        info = UsageInfo(task, {"model": resp.model, "input_tokens": tin, "output_tokens": tout,
                                "latency_ms": int((time.perf_counter() - start) * 1000)},
                         _cost(self.cfg, tin, tout), cost_is_estimate=True)
        if resp.stop_reason == "refusal":
            return ProviderResult(False, self.key, error=f"{task}: the model declined this request", usage=info)
        if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
            return ProviderResult(False, self.key, error=f"{task}: no complete structured output returned", usage=info)
        return ProviderResult(True, self.key, data=resp.parsed_output, usage=info)


def _short(exc: Exception) -> str:
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        err = body.get("error", body)
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])[:200]
    return str(exc)[:200]


LLM_ADAPTERS = {"openai": OpenAICompatibleLLM, "anthropic": AnthropicLLM}
