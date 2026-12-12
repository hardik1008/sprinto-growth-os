# 09 — Milestone Plan, Risks & Open Questions

Each milestone ends with: full test run green, architecture review notes appended here, docs updated, regression check of previous milestones. The next milestone does not start until the previous one works.

| Milestone | Scope | Exit criteria |
|---|---|---|
| **M1 Foundation** | Repo, config, DB + migrations (tenancy, campaigns, companies, integrations, audit, agent runs, usage, suppression), auth + RBAC, Agent 1 (intake: paste/CSV/XLSX, normalise, dedupe, report), provider registry + encrypted credentials + real health checks (Anthropic, Tavily, SearXNG, Hunter, Apollo), Next.js shell with 12 sections, Command Centre from real counts, Campaigns + Company list, Integrations, Audit Trail, Settings, honest empty states | Tests pass; a new user can register, create a workspace, import real URLs, see them deduplicated with reasons, configure & test a provider, see audit entries |
| **M2 Research & qualification** | Celery + Redis, LangGraph pipeline, SSRF-safe fetcher, Trafilatura/Playwright extraction, search adapters, evidence extraction + validation, ICP scoring + gates, Company Intelligence dossier, run timeline UI | Research a real domain end-to-end with a configured LLM key; every score clickable to evidence |
| **M3 Intent, people, emails** | Intent scoring + signals, decision-maker discovery + scoring, email finder/verifier chain (OpenEnrich/Hunter/Apollo), suppression enforcement, Decision Makers UI | Contact selection with explanations; statuses never overstated |
| **M4 Drafting & approval** | Approved-claims library, personalisation brief, drafting, quality rubric + hard failures, draft versioning, hash-bound approvals, Review Studio | Approve/edit/reject/regenerate/change-recipient flows; edit invalidates approval |
| **M5 Gmail, replies, follow-ups** | Google OAuth, guarded send with idempotency, thread sync, reply classification, opt-out handling, follow-up scheduler + approval | No duplicate send under concurrent requests (tested); opt-out halts cadence |
| **M6 Calendar & CRM** | Free/busy slotting, time parsing, booking with re-check and idempotency, CRM adapter + outbox + Twenty adapter | Back-to-back and conflict tests pass; CRM outage doesn't block workflow |
| **M7 Learning & hardening** | Edit diffing, rule proposal (≥3), versioned rules + rollback, analytics from real data, golden evaluation harness, OpenTelemetry/Sentry/LangSmith hooks, retention jobs, rate limits, security review | Evaluation report produced from a human-labelled golden set |

## Technical risks
1. **Source material missing.** Case PDF and whiteboard diagram not provided → requirements may diverge (Q1).
2. **Email-finding accuracy & legality.** Free tiers are tiny (Hunter 50 credits/mo); SMTP probing is unreliable (catch-all, greylisting) and may harm sender reputation if done from the sending domain. We never run SMTP probes from the Gmail sending infrastructure.
3. **Gmail scope verification.** Restricted scopes for external apps require Google security assessment; using an internal Workspace OAuth app is the practical path.
4. **LLM cost.** Opus-class drafting/evaluation for ~15 companies/week is modest, but research extraction over 25 pages × 15 companies can be large; mitigations: page relevance filtering before LLM, prompt caching, per-task model selection after evaluation.
5. **Scraping fragility.** JS-heavy sites, bot protection, robots.txt disallow → explicit "could not retrieve" states.
6. **Stale public data.** Leadership pages lag reality; mitigated by employment-recency scoring and human review.
7. **Evaluation scarcity.** No labelled data exists; golden set must be built by the Growth Lead from real reviewed cases.

## Missing requirements / open questions
* **Q1** Provide the Sprinto case PDF and whiteboard diagram for reconciliation.
* **Q2** Which "OpenEnrich" project is intended (several share the name; github.com/openenrich is the closest match) and will it be self-hosted by Sprinto?
* **Q3** Which CRM does Sprinto use? (No assumption is made.)
* **Q4** Sending mailbox(es): Google Workspace? Daily send caps and warm-up status?
* **Q5** Legal basis / opt-out wording for B2B outreach in target geographies (GDPR, DPDP, CAN-SPAM).
* **Q6** Sprinto's approved product claims and brand voice guide (required before drafting — we will not invent them).
* **Q7** Existing customer list / exclusion list source to avoid prospecting current customers.
* **Q9–Q11** See `11-case-reconciliation.md` §5 (company sourcing, authorised sender, meaning of the ₹1 Cr target).
* **Q8** Who besides the Growth Lead needs access, and with which roles?

## Milestone 1 review notes (completed)

**Verified:** 52 backend tests (domain normalisation, CSV/XLSX/paste parsing, auth, CSRF, rate limiting, intake dedupe within upload and across campaigns, all-invalid intake creates nothing, suppression at intake, RBAC, tenant isolation, encrypted credentials never echoed or audited, failed health check recorded as error with usage, append-only audit log at DB level, last-owner protection). Frontend typecheck, lint and production build are clean. A Playwright run against an isolated, then dropped, database covered register → import (with invalid, duplicate and IP rows) → intake report → campaign → dossier → integration configured with an invalid key → real failure shown → Command Centre → run timeline.

**Bugs found and fixed during verification:** IP addresses passed domain validation, because the custom exception subclassed `ValueError` and was swallowed by the IP probe's `except ValueError`. Pasted values containing spaces were split into several rows.

**Architecture review:**
* Schema covers only M1 tables. Later tables arrive in their own migrations, so no table exists without code that uses it.
* Capability Protocols (`WebSearchProvider`, `WebExtractor`, `LLMProvider`, `EmailFinder`, `EmailVerifier`) are defined but not implemented yet. They are the M2/M3 contract.
* Known limitations carried into M2:
  * The sign-in rate limiter is in-process; it moves to Redis with Celery.
  * SearXNG instance URLs are admin-supplied and may point to private hosts on purpose (self-hosting). The SSRF guard for *research* fetches is part of M2.
  * Password reset requires a mail transport (M5/M7).
  * Dockerfiles and compose are unvalidated because no Docker daemon was available.
  * The Anthropic adapter's health check was not exercised against the live API, because no key was available and the build sandbox's network blocks provider hosts. Provider failures in the sandbox were surfaced exactly as returned.
