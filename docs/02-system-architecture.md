# 02 — System Architecture

## 1. High-level view

```
┌───────────────────────────── Browser ─────────────────────────────┐
│ Next.js (App Router, TS, Tailwind, shadcn-style UI, TanStack Query)│
└──────────────▲─────────────────────────────────────────────────────┘
               │ same-origin /api/* (Next.js rewrite → FastAPI)
               │ httpOnly session cookie; no secrets in the browser
┌──────────────┴─────────────────────────────────────────────────────┐
│ FastAPI (Python 3.12+, Pydantic v2, SQLAlchemy 2, Alembic)          │
│  ├─ API routers (auth, campaigns, companies, integrations, audit…)  │
│  ├─ Domain services (intake, scoring, approval, sending guard…)     │
│  ├─ Provider adapters (search, extract, enrich, email, LLM, CRM…)   │
│  └─ Guards: RBAC, deterministic action validators, audit logger     │
└──────▲─────────────────────▲───────────────────────────▲───────────┘
       │ enqueue             │ SQL                        │ HTTPS
┌──────┴──────┐      ┌───────┴────────┐        ┌─────────┴──────────┐
│ Redis       │◄────►│ PostgreSQL 16  │        │ External providers │
│ (broker,    │      │ (+ pgvector    │        │ Anthropic, Tavily, │
│ rate limits)│      │  from M4)      │        │ SearXNG, Hunter,   │
└──────▲──────┘      └───────▲────────┘        │ Apollo, Gmail,     │
       │                     │                 │ Calendar, CRM…     │
┌──────┴─────────────────────┴───┐             └─────────▲──────────┘
│ Celery workers                  │─────────────────────────┘
│  └─ LangGraph pipelines with a  │
│     Postgres checkpointer       │
└─────────────────────────────────┘
```

## 2. Layers and responsibilities

| Layer | Responsibility | Must never |
|-------|----------------|-----------|
| Frontend | Render real backend data; forms with Zod validation; optimistic UI only for reversible local state | Hold secrets; call providers directly; fabricate numbers |
| API | AuthN/Z, validation, orchestration entry points, read models | Perform long-running work in request thread (> ~2 s) |
| Domain services | Deterministic business rules: normalisation, scoring math, gates, approval binding, send eligibility | Trust LLM output without validation |
| Agents (LLM-backed) | Extraction, classification, drafting, summarisation — always returning structured, schema-validated output | Take external actions directly; mark their own claims as verified |
| Adapters | One interface per capability; one implementation per provider; uniform error + usage reporting | Return fabricated data on failure |
| Workers | Background execution, retries, checkpoint/resume | Skip the deterministic guard before external actions |

## 3. The "LLM proposes, code disposes" principle

Every external action (send email, create calendar event, write CRM) goes through a **deterministic backend guard** that re-validates preconditions from the database at execution time (approval exists and matches hash, recipient not suppressed, no prior send with the same idempotency key, account connected, limits respected). LLM output can only ever *propose* an action; it cannot authorise one.

Likewise for evidence: an LLM can *extract* a claim from a fetched document, but the claim is only stored as evidence if the supporting excerpt is found verbatim (after whitespace normalisation) in the retrieved source text. Claims without a verbatim anchor are stored as `inference` with reliability ≤ 0.25.

## 4. Orchestration

* **Unit of work:** an `agent_run` (e.g. "research company X in campaign Y"). Each step emits `agent_run_events` (started, tool_call, tool_result, decision, error, completed) — this powers the inspectable timeline.
* **Engine:** LangGraph `StateGraph` per pipeline (research → validate → qualify → intent → contacts → verify → personalise → draft). Checkpoints persisted with the LangGraph Postgres saver so a crashed worker resumes from the last completed node.
* **Human approval** is modelled as **database state**, not as a long-lived in-memory interrupt. The graph ends at `awaiting_review`; approval creates an `approvals` row; sending is a separate, guarded job. (Rationale in ADR-0004.)
* **Queue:** Celery on Redis. Tasks are idempotent and keyed (`agent_run_id`), with exponential backoff for provider errors classified as transient.

## 5. Provider adapter model

```
Capability interface (Protocol)      Implementations (priority order, configurable)
─────────────────────────────────    ───────────────────────────────────────────────
WebSearchProvider                    Tavily → SearXNG
WebExtractor                         Trafilatura (static) → Playwright (JS-rendered)
CompanyEnricher                      Official site (always) → Apollo (optional)
PersonDiscovery                      Public leadership/about pages → Apollo (optional)
EmailFinder                          OpenEnrich (self-hosted) → Hunter → Apollo
EmailVerifier                        OpenEnrich → Hunter
LLMProvider                          Anthropic (primary) → Ollama (dev only)
MailProvider                         Gmail API
CalendarProvider                     Google Calendar API
CRMProvider                          none (default) | Twenty | others via adapter
```

Every adapter call returns `ProviderResult(ok, data, error, usage)`; failures are surfaced, recorded in `usage_records`/`agent_run_events`, and the **next provider in the chain is tried only if one is configured**. If none succeed the outcome is an explicit `unavailable` / `insufficient_evidence` state — never a fabricated result.

## 6. Data flow for one company (target state)

1. Intake normalises `https://www.Acme.io/pricing?x=1` → `acme.io`, dedupes within workspace.
2. Research fetches official pages (home, product, security/trust, careers, about/leadership, customers, newsroom) + search results for funding/compliance news.
3. Evidence validation extracts claims with verbatim excerpts, assigns source category & reliability, freshness, contradiction and duplicate checks.
4. ICP + intent scoring: LLM maps evidence to rubric anchors; **scores are computed in code** from anchor selections and evidence weights; gates are deterministic.
5. Decision-maker discovery → contact scoring → email discovery → verification (status taxonomy, never overstated).
6. Personalisation + drafting with active learning rules → quality rubric + hard-failure checks (claim-by-claim grounding against evidence).
7. Review studio → approval bound to SHA-256 of `(subject, body, recipient, from_account)`.
8. Guarded send → thread tracking → reply classification → follow-ups / meeting booking → CRM sync.

## 7. Deployment topology

* `docker-compose.yml` for local/self-hosted: postgres (pgvector image), redis, searxng (optional profile), api, worker, web.
* Production: any container platform; managed Postgres (Supabase acceptable); Redis; secrets from the platform's secret manager; `APP_ENCRYPTION_KEY` rotated via key list (MultiFernet).

## 8. Observability

Structured JSON logs (request id, workspace id, run id), OpenTelemetry tracing (FastAPI + SQLAlchemy + httpx instrumentation), Sentry for exceptions (optional DSN), LangSmith tracing for LLM calls (optional). All are **off unless configured** — no dependency is required for the app to run.
