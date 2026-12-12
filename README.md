# Sprinto Growth OS

An evidence-driven AI sales-intelligence and outbound platform for Sprinto's Growth Lead. It researches companies, qualifies them against Sprinto's ICP, finds the right decision-maker, drafts personalised first-touch emails for human approval, then handles replies, follow-ups, meetings and CRM updates. Every score and recommendation can be traced back to its evidence.

> **Rule Zero:** the application only shows real records: data you supply, data from connected integrations, and verified processing results. There is no seed data, no demo mode and no mock fallback. Empty means empty, disconnected means disconnected, and a failure shows the real error.

## Milestone status

| Milestone | Status |
|---|---|
| **M1 Foundation**: auth and RBAC, database and migrations, campaign intake (paste/CSV/XLSX), provider framework with encrypted credentials and real health checks, audit trail and agent-run timelines, Command Centre, the 12-section UI with honest empty states | ✅ Done |
| **M2 Research, evidence and ICP qualification**: Celery + Redis jobs, SSRF-safe crawler (robots.txt, redirects re-checked, size caps), Tavily/SearXNG search, OpenAI-compatible and Anthropic LLM adapters, claim extraction with verbatim excerpt verification, deterministic ICP scoring with gates, evidence dossier UI | ✅ Done: backend tests pass; live calibration on 10 real companies (results and known variance in docs/09) |
| **M3 Intent, people, emails**: median-of-3 ICP scoring with split/near-threshold flags, homepage retry, buying intent, decision-maker discovery and deterministic contact scoring, Hunter/Apollo email finding and verification, Decision Makers page | ✅ Done: 139 backend tests; live checks in docs/09 |
| **M4 Drafting, quality, approval**: approved-claims library, deterministic personalisation brief, draft → judge → retry loop, code-scored quality rubric with hard failures, immutable versions, hash-bound approvals, recipient gate, Review Studio | ✅ Done: 159 backend tests; live check in docs/09 |
| **M5 Gmail, replies, follow-ups**: Google OAuth (Gmail + Calendar), guarded idempotent send, mailbox sync with reconciliation of interrupted sends, rule-then-model reply classification with fixed actions, immediate opt-out/bounce suppression, follow-ups drafted for approval, Conversations and Follow-ups pages, Celery worker + beat in Compose | ✅ Done: 174 backend tests (Gmail faked; not exercised live, no Google OAuth client available) |
| **M6 Calendar, meetings, CRM**: meeting rules (weekdays, working hours, minimum gap, notice), free slots from Google free/busy, a "times offered" email that goes through Review Studio, reply-detected slot acceptance, idempotent booking re-checked right before the event is created, cancel/decline handling, transactional CRM outbox with an ordered, retried Twenty adapter, Meetings page | ✅ Done: 184 backend tests (Calendar and Twenty faked; not exercised live) |
| **M7 Learning, analytics, hardening**: deterministic edit comparison, rules proposed from ≥3 companies, human activation with rewording, versioning and rollback, rules recorded on each draft version, Learning Lab and Analytics pages from real data only, per-session rate limits, security headers and CSP, daily retention job, right to erasure with hashed suppression, reply-classifier evaluation harness | ✅ Done: 200 backend tests; security review in docs/08 |

Design documents are in [`docs/`](docs):
[PRD](docs/01-product-requirements.md) ·
[Architecture](docs/02-system-architecture.md) ·
[ADRs](docs/03-architecture-decisions.md) ·
[Agent workflow](docs/04-agent-workflow.md) ·
[Integrations](docs/05-integration-matrix.md) ·
[Database](docs/06-database-schema.md) ·
[Scoring rubrics](docs/07-scoring-rubrics.md) ·
[Security & privacy](docs/08-security-privacy.md) ·
[Milestones, risks & open questions](docs/09-milestone-plan.md) ·
[API](docs/10-api.md) ·
[ICP calibration set](backend/evals/icp_calibration.json) ·
[Case reconciliation](docs/11-case-reconciliation.md)

## Repository layout

```
backend/    FastAPI + SQLAlchemy 2 + Alembic (Python 3.12+)
  app/api/            routers (auth, campaigns, companies, integrations, workspace, activity)
  app/services/       domain logic (intake, domain normalisation, audit + run recorder)
  app/integrations/   provider registry, capability interfaces, real health checks
  alembic/            migrations
  tests/              pytest suite (isolated test database)
frontend/   Next.js 16 (App Router) + Tailwind 4 + TanStack Query
docs/       design documents
```

## Run it on your computer (one command)

You need Python 3.12+, Node.js 22+ and Docker Desktop, which must be open and running. On macOS or Linux:

```bash
git clone https://github.com/hardik1008/sprinto-growth-os.git && cd sprinto-growth-os && ./scripts/run-local.sh
```

Already cloned? Pull the latest version first:

```bash
git pull && ./scripts/run-local.sh
```

The script:
* checks each requirement and says exactly what is missing
* runs its own Postgres and Redis in Docker on ports 55432 and 56379, so a database already on your machine does not conflict
* installs everything
* writes `backend/.env` with new secret keys
* applies migrations
* starts the API, worker, scheduler and web app, then opens http://localhost:3000

Register there: the first account owns the workspace. The app starts empty. Ctrl+C stops it, and running the script again reuses everything.

If something fails, the script prints the reason and the end of the relevant log. Full logs are in `.local-logs/`. On Windows, run it inside WSL (Ubuntu).

## Local development

Prerequisites: Python 3.12+, Node 22+, PostgreSQL 16, Redis 7.

```bash
createuser sgos --pwprompt && createdb -O sgos sgos && createdb -O sgos sgos_test
```

```bash
cd backend && python -m venv .venv && .venv/bin/pip install -e ".[dev]"
```

Create `backend/.env` from `.env.example`. Generate the keys with:

```bash
python -c "import secrets;print(secrets.token_urlsafe(48))"
```

```bash
python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
```

```bash
cd backend && .venv/bin/alembic upgrade head && .venv/bin/uvicorn app.main:app --reload --port 8000
```

In a second terminal, start the background worker (research runs here):

```bash
cd backend && .venv/bin/celery -A app.jobs worker --loglevel=INFO --concurrency=2
```

```bash
cd frontend && npm install && npm run dev
```

Open http://localhost:3000. The first person to register creates the workspace and becomes its owner. Registration then closes, and owners and admins add members under **Settings → Members** (set `ALLOW_OPEN_REGISTRATION=true` to change this).

Then go to **Integrations** and connect a language model: either the **OpenAI-compatible** provider (OpenAI, or any service with the same API — Gemini, Groq, OpenRouter, Ollama — via its base URL) or **Anthropic Claude**. Both bill per token and separately from any chat subscription. Connecting **Tavily** (free tier: 1,000 searches a month) adds web search; without it, research uses the company's own website only.

To research companies, open a campaign and press **Research**. Each run is visible step by step under **Audit Trail → Agent runs**.

### Tests

```bash
cd backend && .venv/bin/pytest
```

The suite runs only against a database whose name contains `sgos_test` (override with `TEST_DATABASE_URL`). It refuses any other database, so fixtures can never reach application data.

```bash
cd frontend && npx tsc --noEmit && npx eslint src && npx next build
```

### ICP calibration (costs real API credits)

`backend/evals/` holds ten real companies with a written hypothesis of the right decision. The runner works only on a database whose name contains `eval`, so these companies never enter the application:

```bash
cd backend && EVAL_DATABASE_URL=postgresql+psycopg://sgos:PASSWORD@localhost:5432/sgos_eval EVAL_LLM_API_KEY=... EVAL_TAVILY_API_KEY=... .venv/bin/python -m evals.run_calibration
```

## Deployment

`docker-compose.yml` defines `db` (Postgres 16 with pgvector), `redis`, `api`, `web` and an optional `searxng` profile. Provide `POSTGRES_PASSWORD`, `APP_SECRET_KEY` and `APP_ENCRYPTION_KEY` in the environment, then:

```bash
docker compose up --build
```

> The Dockerfiles and compose file have not been run yet: no Docker daemon was available in the build environment. Validate them in your environment before relying on them.

For production:
- Put the web container behind TLS and set `COOKIE_SECURE=true` and `APP_ENV=production` (this also disables `/api/docs`).
- `API_ORIGIN` is read when the frontend is built, because Next.js compiles rewrites into the build.
- Rotate `APP_ENCRYPTION_KEY` by putting a new key first in the comma-separated list. Stored credentials are re-encrypted when next saved.
- Back up Postgres. `audit_logs` is append-only: a database trigger blocks UPDATE and DELETE.

## Security notes
- Provider credentials are Fernet-encrypted at rest, write-only through the API, and never logged or sent to the browser.
- The browser talks only to Next.js, which proxies `/api/*` to FastAPI. The session is an httpOnly cookie, and state-changing requests need a custom header (CSRF defence).
- Role and membership are re-read from the database on every request.
- Sign-in is rate-limited in-process for now; Milestone 2 moves this to Redis.
