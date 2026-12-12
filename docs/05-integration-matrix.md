# 05 — Tool & Integration Matrix

Quota/pricing facts checked December 2026 from vendor pages; they change — the app records actual usage per call and never assumes remaining quota.

| Capability | Provider | Type / licence | Cost (as checked) | Auth | Role | Health check (real call) | Milestone |
|---|---|---|---|---|---|---|---|
| LLM | Anthropic Claude | Hosted API | Pay per token (e.g. Opus 5.5 $4 / $20 per MTok in/out). **Separate from Claude subscriptions.** | API key | Primary | `GET /v1/models` (list 1) | M1 adapter, used from M2 |
| LLM | OpenAI-compatible (OpenAI, Gemini, Groq, OpenRouter, Ollama) | Hosted API or self-hosted | Per provider; OpenAI is prepaid; some providers have rate-limited free tiers | API key (+ optional base URL) | Primary when configured (ADR-0016) | `GET /models/{model}` (no tokens) | M2 |
| LLM | Ollama | Self-hosted, MIT | Free | none | Dev/experiments only | `GET /api/tags` | M2 |
| Web search | Tavily | Hosted API | Free 1,000 credits/mo; ~$0.008/credit PAYG | API key | Preferred if configured | Minimal search (costs 1 credit — user-initiated only) | M1 config, M2 use |
| Web search | SearXNG | Self-hosted, AGPL-3.0 | Free | none (instance URL) | Fallback / default | `GET /search?q=…&format=json` | M1 config, M2 use |
| Extraction | Trafilatura | Library, Apache-2.0 | Free | — | Static pages | n/a | M2 |
| Extraction | Playwright (Chromium) | Library, Apache-2.0 | Free | — | JS-rendered pages | n/a | M2 |
| Enrichment / email | OpenEnrich | Self-hosted, AGPL-3.0 | Free engine; BYO provider keys | instance URL | Local-first finder/verifier | **Pending confirmation of project/API (Q2)** | M3 |
| Email find/verify | Hunter | Hosted API | Free 50 credits/mo pooled | API key | Optional | `GET /v2/account` (free) | M1 config, M3 use |
| People/org data | Apollo | Hosted API | Plan-dependent; free-plan endpoint access unclear | API key (`x-api-key`) | Optional | `GET /api/v1/auth/health` | M1 config, M3 use |
| Mail | Gmail API | Google | Free within quotas | OAuth 2.0 | Send + read replies | `users.getProfile` | M5 |
| Calendar | Google Calendar API | Google | Free within quotas | OAuth 2.0 | Free/busy + events | `calendarList.list` | M6 |
| CRM | Twenty | Self-hosted, AGPL-3.0 (or cloud) | Free self-hosted | API key | Optional adapter | `GET /rest/…` metadata | M6 |
| Errors | Sentry | Hosted / self-hosted | Free dev tier | DSN | Optional | — | M7 |
| LLM tracing | LangSmith | Hosted | Free dev tier | API key | Optional | — | M7 |
| Tracing | OpenTelemetry | Open standard | Free | — | Optional exporter | — | M7 |

## Fallback chains (configurable order)

| Capability | Chain | Terminal state if all fail |
|---|---|---|
| Search | Tavily → SearXNG | "Search unavailable — research limited to official website" |
| Extraction | Trafilatura → Playwright | Page recorded with fetch error |
| Email find | OpenEnrich → Hunter → Apollo | `unknown` (not sendable) |
| Email verify | OpenEnrich → Hunter | `unknown` (not sendable) |
| LLM | Anthropic → (none in prod) | Run fails with provider error; retry is user-initiated |

## Rate limiting & budgets
* Token bucket per `(workspace, provider)` in Redis; provider 429s honour `Retry-After`.
* `usage_records` row per billable call: provider, operation, units (tokens/credits/requests), estimated cost (from a versioned price table), run id.
* Workspace monthly budget per provider; when exceeded, new runs are blocked with an explicit message (no partial silent degradation).
