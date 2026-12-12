# 03 — Architecture Decision Records

Format: Context → Decision → Consequences. Status is *Accepted* unless noted. Facts about third-party services were checked in December 2026; re-verify before relying on quotas.

---

## ADR-0001 — Monorepo with a Python API and a Next.js web app

**Context.** Agent work (scraping, extraction, LLM orchestration) has the strongest ecosystem in Python; the UI requirements (premium, typed, componentised) fit Next.js + TypeScript.
**Decision.** One repository: `backend/` (FastAPI) and `frontend/` (Next.js). The browser talks only to Next.js, which rewrites `/api/*` to FastAPI so the session cookie is same-origin and no API keys ever reach the client.
**Consequences.** Two toolchains; contract kept in sync via FastAPI's OpenAPI schema and hand-written Zod schemas for forms.

## ADR-0002 — Synchronous SQLAlchemy 2.0 + psycopg 3

**Context.** Celery workers, LangGraph's Postgres saver and Alembic are all simplest with sync DB access. FastAPI runs sync endpoints in a threadpool.
**Decision.** Sync SQLAlchemy 2.0 ORM (typed `Mapped[]`), psycopg 3 driver, Alembic migrations. Async only for outbound HTTP inside adapters where concurrency matters.
**Consequences.** Simpler transaction reasoning; adequate for the expected load (tens of companies/week per workspace).

## ADR-0003 — Local first-party authentication (Supabase optional later)

**Context.** Brief allows Supabase. A hard dependency on a hosted auth service makes local/self-hosted setups harder and tests slower.
**Decision.** Email + password with Argon2id hashing, server-side signed JWT in an `httpOnly`, `SameSite=Lax`, `Secure` (in prod) cookie; workspace membership with roles (owner/admin/growth_lead/reviewer/viewer). The first registration creates a workspace owned by that user. Google OAuth is used for *integrations* (Gmail/Calendar), not for login, in v1.
**Consequences.** We own password reset (M7, requires a mail transport) and brute-force protection (rate limiting on `/auth/login`).

## ADR-0004 — LangGraph for pipelines; human approval as database state

**Context.** The brief asks for persistent state, checkpointing, conditional transitions, approval interruptions, retry and resume. LangGraph provides checkpointing and conditional edges. However, approvals can wait days and must be auditable, queryable, bound to a content hash and invalidated by edits — properties of a relational record, not a paused graph.
**Decision.** Use LangGraph (with the Postgres checkpointer) for the *research→draft* pipeline and for reply handling. Pipelines terminate at `awaiting_review`. Approvals, sends, follow-ups and bookings are separate guarded jobs that read DB state. LangGraph is introduced in M2 (not needed in M1).
**Consequences.** No hidden state in checkpoints that the UI depends on; every business state is a row.

## ADR-0005 — Celery + Redis for background work

**Context.** Research jobs take minutes and must survive restarts; follow-ups need scheduled execution.
**Decision.** Celery with Redis broker, `acks_late`, idempotent tasks keyed by run id, beat scheduler for follow-up due checks. Redis also backs rate-limit token buckets.
**Alternatives.** Dramatiq/arq are lighter; Celery chosen for maturity, scheduling and operator familiarity.
**Consequences.** Introduced in M2 when the first long-running job exists. M1 intake runs synchronously (bounded: ≤ 500 rows per upload).

## ADR-0006 — Provider adapters with explicit degradation, never fabrication

**Decision.** One Protocol per capability (see architecture §5), a registry describing each provider (capability, config fields, secret fields, docs URL, cost model), credentials stored encrypted per workspace, health checks that make a **real, cheap** call. Fallback chains are explicit and recorded. Failure ends in a visible state.

## ADR-0007 — Anthropic Claude as primary LLM behind an abstraction

**Context.** Claude API billing is separate from any Claude.ai subscription; the user must supply an API key (or the deployment uses a Console sign-in profile).
**Decision.** `LLMProvider` interface; `AnthropicProvider` using the official `anthropic` Python SDK; default model `claude-opus-5-5` (configurable per task, e.g. a cheaper model for classification once evaluations show parity). Structured outputs via `messages.parse` with Pydantic schemas; adaptive thinking; refusals handled explicitly (`stop_reason == "refusal"` → surfaced as a failure, never silently retried as success). Optional `OllamaProvider` for local experimentation only — never the default for production drafting.
**Consequences.** Cost tracked per call from `usage` (input/output/cache tokens) into `usage_records`.

## ADR-0008 — Research stack: Tavily (optional) → SearXNG; Trafilatura → Playwright

**Facts checked.** Tavily free tier: 1,000 API credits/month, no card; pay-as-you-go ≈ $0.008/credit. SearXNG is self-hosted (AGPL-3.0) with a JSON API that must be enabled in `settings.yml`.
**Decision.** Search: Tavily when a key is configured, else SearXNG. Extraction: Trafilatura for static HTML (fast, no browser); Playwright (Chromium) only when the static fetch yields too little text. **Crawl4AI and Firecrawl are not adopted in v1**: Crawl4AI duplicates Playwright + Trafilatura and adds a heavy dependency tree; Firecrawl is a paid hosted service. Either can be added behind `WebExtractor` later.
**Consequences.** Without Tavily or a SearXNG instance, research is limited to the company's own website — the UI states this explicitly.

## ADR-0009 — Contact and email intelligence

**Facts checked.**
* *OpenEnrich* (github.com/openenrich, AGPL-3.0): a self-hosted lead-enrichment waterfall with a local email finder/verifier that crawls the company site, infers the address pattern and checks the mail server, bucketing results (e.g. safe / will bounce / risky / not sure). Because the name is shared by several unrelated projects, **the exact project and its API contract must be confirmed by the user before an adapter is written** (open question Q2).
* *Hunter*: free plan = 50 credits/month pooled across search and verification; API key available from the dashboard; account endpoint is free to call.
* *Apollo*: REST API with key; docs conflict on which people/org endpoints are available on free plans; 403 can mean plan or key-scope restriction. Treated as optional.
**Decision.** Public sources (official leadership/about/team pages, press releases) are the baseline for person discovery. Email finder chain: OpenEnrich (if a self-hosted instance URL is configured) → Hunter → Apollo. Verification statuses are mapped conservatively into our taxonomy; SMTP/MX checks never upgrade an address to "verified" on their own when the domain is catch-all or the check is inconclusive.
**Consequences.** With no providers configured, contacts can still be discovered from public pages, but email status will be `unknown` and sending to `unknown` is blocked.

## ADR-0010 — Gmail and Google Calendar via OAuth 2.0 (M5/M6)

**Rejected alternative: Resend** (named on the whiteboard). Its Acceptable Use Policy prohibits cold outreach and requires opted-in recipients, so it cannot be used for first-touch prospecting.

**Decision.** Google OAuth (offline access) per connected mailbox; refresh tokens encrypted at rest; minimum scopes (`gmail.send`, `gmail.readonly` or `gmail.modify` for thread labelling, `calendar.events`, `calendar.freebusy`). Reply ingestion by Gmail `history` polling (push via Pub/Sub optional). Note: sensitive/restricted Gmail scopes require Google app verification for external users — an internal (Workspace) OAuth app avoids this for Sprinto's own domain.

## ADR-0011 — CRM is provider-agnostic; no default provider

**Decision.** `CRMProvider` interface (upsert company/contact, log activity, set status). No CRM is assumed. First concrete adapter: Twenty (self-hostable, open API) — only if configured. Every change is a row in `crm_outbox` with its outcome and last error; outbox pattern so a CRM outage never blocks the core workflow.

## ADR-0012 — Credentials encryption

**Decision.** Fernet (AES-128-CBC + HMAC-SHA256) via `cryptography`, keyed by `APP_ENCRYPTION_KEY` (MultiFernet supports rotation with comma-separated keys). Secret fields are write-only through the API: responses expose only `configured: true` and the last 4 characters.

## ADR-0013 — UI components: shadcn-style local components, not a component dependency

**Decision.** Components live in `frontend/src/components/ui` (shadcn pattern: owned source, Radix primitives where accessibility requires — dialog, dropdown, tooltip, tabs). Tailwind with a custom neutral/amber/green token palette, Inter variable font for UI, a serif display face for headings sparingly. Framer Motion only for page/section transitions and score reveal — no decorative animation.

## ADR-0014 — pgvector deferred to M4/M7

**Context.** Semantic retrieval is useful for learning-rule examples and evidence de-duplication, not for M1–M3.
**Decision.** Use the `pgvector/pgvector:pg16` image in Docker so it is available, but enable the extension in the migration that first needs it.

## ADR-0015 — Domain parsing with the Public Suffix List, offline

**Decision.** `tldextract` with its bundled PSL snapshot and network refresh disabled (deterministic, works offline, no surprise outbound calls). Intake validation is syntactic + PSL; DNS resolution is checked in research (M2) and failures are shown, not hidden.

## Dependencies and their purposes (Milestone 1)

| Package | Purpose |
|---------|---------|
| fastapi, uvicorn | HTTP API |
| pydantic, pydantic-settings | Validation and configuration |
| sqlalchemy, psycopg[binary], alembic | ORM, driver, migrations |
| argon2-cffi | Password hashing |
| pyjwt | Session tokens |
| cryptography | Credential encryption |
| tldextract | Domain normalisation |
| openpyxl | Excel intake |
| python-multipart | File uploads |
| httpx | Provider health checks |
| anthropic | Claude API adapter |
| pytest | Tests (dev only) |
| next, react, typescript, tailwindcss | Web app |
| @tanstack/react-query | Server state |
| react-hook-form, zod, @hookform/resolvers | Forms + validation |
| framer-motion | Restrained motion |
| @radix-ui/* (dialog, dropdown-menu, tooltip, tabs) | Accessible primitives |
| lucide-react | Icons |

## ADR-0016 — Provider-neutral LLM: OpenAI-compatible adapter alongside Anthropic (M2)
**Context.** The Growth Lead cannot fund Anthropic API credits and asked to use an OpenAI key instead.
**Decision.** Add an `openai` adapter using Chat Completions with JSON-schema structured output (`chat.completions.parse`) and a configurable base URL, so the same code serves OpenAI, Gemini's OpenAI-compatible endpoint, Groq, OpenRouter or a local Ollama server. Anthropic stays available (`beta.messages.parse` with server-side refusal fallbacks). The workspace uses the highest-priority LLM integration that is configured or connected; one that failed its last test is not used. Both adapters only *propose* — every number and decision is computed in code (docs/07).
**Consequence.** Extraction quality varies by model; the calibration set (`backend/evals`) must be re-run whenever the model changes. Cost is recorded per call from optional per-million-token prices entered on the Integrations page.

## ADR-0017 — M2 pipeline as plain staged code; LangGraph deferred (amends ADR-0004)
**Context.** Research → evidence → ICP is linear with no human interruption; LangGraph's checkpointing would add a dependency without adding a branch or a pause.
**Decision.** Implement it as explicit steps in `app/services/research/pipeline.py`, each committing its progress and timeline event, run by a Celery task. A failed run is re-run from the start (fetches are cheap and idempotent per run). LangGraph is reconsidered in M4/M5, where drafting loops and reply handling branch.

## ADR-0018 — Evidence is per run; documents unique per (run, content hash)
**Decision.** `research_documents` and `company_evidence` carry `run_id`; an ICP assessment points to its run, so a dossier always shows the exact evidence a score was computed from, and re-research never mutates history. (Supersedes the `U(company_id, content_sha256)` constraint planned in docs/06.)
