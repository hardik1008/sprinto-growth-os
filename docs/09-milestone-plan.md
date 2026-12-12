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

## Milestone 2 review notes

**Built:** Celery + Redis job queue (`app/jobs.py`); SSRF-safe fetcher (http/https on default ports only, no IP literals or private/internal names, every resolved address must be public, each redirect re-checked, robots.txt honoured, 2 MB cap, HTML/text only); Trafilatura extraction (dates only from page markup, never guessed from body text); link selection by URL path first, with probes of `/careers`, `/jobs`, `/security`, `/trust`; Tavily and SearXNG search adapters (results on reputable/official domains are fetched; the rest are stored as 0.30-reliability snippets); OpenAI-compatible and Anthropic structured-output adapters; claim extraction in batches with prompt-injection rules; **verbatim excerpt verification in code**; per-run de-duplication; ICP scoring per docs/07 (LLM proposes anchors and cites evidence ids; code applies minimum reliability, staleness, inference cap, unknown-not-zero, coverage, rejection and review gates, bands); dossier with ICP breakdown, gates, evidence (facts vs weak signals) filterable per criterion, sources with fetch errors, live run progress; campaign-level "Research N"; companies list scores.

**Verified:** 85 backend tests — fetch policy (unsafe URLs, private DNS answers, redirect to a private host, robots.txt, content type, size cap), excerpt verification, confidence formula, every scoring rule and gate, the full pipeline with test-only fake adapters (fabricated excerpt rejected and ignored, weak snippet cannot score, injected instruction stays inside the untrusted block), honest failure on model error, unreachable-site gate, API queueing, duplicate-run prevention, queue-down 503, campaign research. Live, against the real internet with the real worker: rocketlane.com — 23 of 25 sources retrieved (homepage, trust centre, pricing, press, customer stories, Tavily results including its own press releases), then OpenAI rejected the key as expired and the run failed with that exact message; no score was produced.

**Live calibration (OpenAI `gpt-5.4-mini` + Tavily, 10 real companies, `backend/evals`):** about 18k input / 5k output tokens and 4 Tavily searches per company; 30–40 s each. 85–95% of extracted excerpts were found verbatim in their sources.

| Run | Scorer | Agreement | What it revealed |
|---|---|---|---|
| 1 | icp-v1 | 7/10 | SpotDraft (contract automation) rejected as a compliance competitor; 0.30 snippets counted as "conflicts" against official pages (Rocketlane, Hevo, Shopify sent to review) |
| 2 | icp-v2 | 9/10 | Competitor gate still fired on companies that merely *hold* SOC 2 (Hevo, Chargebee, Shopify) — right decisions for the wrong reason |
| 3 | icp-v3 | 7/10 | Gates now correct (only Vanta rejected as competitor). Misses are run-to-run variance: Zomato's site timed out (coverage 55% → 15%, so `insufficient_evidence`); Rocketlane 69.5 / 59.5 / 62.0 straddles the 65 line; Hevo 63.4 vs a hypothesis of review |

Conclusions: (1) agreement is not the metric to optimise on ten labels written by us — Spyne's hypothesis was wrong (it already holds ISO 27001 and SOC 2); (2) decisions within ~±7 points of a band edge are not stable on a single scoring call; (3) unreachable sites legitimately reduce coverage. Next (M3): score each company 3× and take the median per criterion, show "near threshold" on the dossier, retry homepage fetches once after a timeout, and grow the labelled set with Growth-Lead judgements before claiming accuracy.

**Known limitations carried forward:**
* DNS rebinding between check and connect is mitigated in production only by an egress proxy that blocks private ranges (documented in the fetcher).
* JS-only pages are read through their static HTML; a Playwright fallback is deferred until extraction misses are measured.
* A runtime authentication failure fails the run but does not yet flip the integration to "error"; the next health test does.
* The customer exclusion gate reports "not checked" until a customer list exists (Q7).
* Buying intent (Agent 5) moved to M3 with decision-makers, as in docs/06.

## Milestone 3 review notes (completed)

### Part 1: scoring stability (done)

**Built:** each research run scores the same evidence with 3 independent calls (`ICP_SCORING_SAMPLES`, 1–5) in parallel; code scores each sample with the unchanged rubric and keeps the **median** (lower middle for an even count). If the samples reach different decisions, a `split_decision` review gate sends the company to **needs review**. A score within 5 points of 65 or 80 is flagged `near_threshold` (shown on the dossier and in tables; it never changes the decision). A majority of samples must succeed, else the run fails with the provider's error; one failed sample is flagged `partial_samples`. A homepage that times out or drops the connection is retried once after 3 s; HTTP refusals (403, robots.txt) are final. Prompt version `icp-v4`; migration `0003` adds `icp_assessments.samples` and `.flags`.

**Verified:** 111 backend tests (median, split, even count, near-threshold boundaries, gate/coverage exclusions, partial and majority failure, homepage retry vs no retry on 403). Live, each company run twice end to end:

| Company | Run 1 (samples) | Run 2 (samples) | Decision both runs |
|---|---|---|---|
| rocketlane.com | 59.5 (62.0, 59.5, 59.5) | 59.5 (59.5, 59.5, 59.5) | not qualified |
| spotdraft.com | 72.0 (74.0, 67.0, 72.0) | 74.0 (72.0, 74.0, 74.0) | needs review |
| hevodata.com | 64.5 (64.5, 66.5, 55.0) | 64.5 (59.0, 66.5, 64.5) | needs review: split samples, near threshold |
| zomato.com | 19.7, not-B2B gate | 5.2, not-B2B gate | not qualified |

Every company now reaches the same decision on repeat runs (in M2, Rocketlane gave three different scores across three runs). Rocketlane is consistently below 65 because its own pages show multiple certifications and an in-house GRC team (compliance urgency 4/25); our "should qualify" hypothesis was probably wrong. Whether a compliance-mature company should still be pursued is a **Growth Lead decision** about the rubric, not a scoring bug. Cost: scoring is now 3 calls, adding roughly 40–60% to the model tokens per company; Tavily use is unchanged.

**Still open:** labelled companies judged by the Growth Lead (accuracy is still measured against our own hypotheses); per-run evidence extraction itself still varies (Zomato's coverage was 80% vs 55%).

### Part 2: buying intent, decision-makers, email discovery (done)

**Built:**
* **Agent 5, buying intent** (`scoring/intent.py`, docs/07 §2): scored in the research run from the same verified evidence (two new extraction tags: `audit_timeline`, `international_expansion`). The model proposes an anchor per signal; code applies reliability, freshness and unknown-not-zero, computes coverage and the band (coverage < 40% → unknown) and names the strongest trigger for drafting. A failed intent call never fails qualification.
* **Agent 6, decision-makers** (`people/discovery.py`, `scoring/contact.py`): reuses the research run's official pages, probes `/team`, `/leadership`, `/about-us`…, and runs two people searches. The model lists people with a verbatim excerpt. Code checks that the excerpt is in the source, that it contains the name and at least half the title words (upgraded titles are rejected), and that third-party mentions name the company. Scoring is **fully deterministic** from the title, the source and the company's size band (docs/07 §3). Departed people ("former", "ex-", "previously") are rejected, and roles with no link to security or compliance (CMO, CFO, COO) are never chosen, however senior. Re-runs keep history and carry over email results so credits are not spent twice. Reviewers can override the primary with a recorded reason.
* **Agent 7, email** (`providers/email.py`): Hunter finder + verifier and Apollo people match. The primary contact is searched automatically and others on request. Addresses outside the company's domain, or already used by another contact, are discarded. Statuses are mapped conservatively (accept-all → `catch_all`, webmail → `risky`), and every call is logged in `contact_verifications`. Suppressed domains are never searched. Addresses are never guessed from name patterns.
* Qualified and needs-review companies go on to discovery automatically (`AUTO_DISCOVER_CONTACTS`).
* UI: intent card and list column, Decision-makers section on the dossier (score breakdown, quoted sources, email status with explanation, Find email, Make primary), Decision Makers page with rank and email-status filters.

**Verified:** 139 backend tests: title rules (including comma and Spanish titles), contact scoring and ranking, intent scoring (stale funding halved, unknown audit signal not zero), intent failure isolation, discovery end to end (fabricated person, upgraded title, departed person, accept-all domain), contact not found, suppressed domain, off-domain address, re-run history, extraction failure, API flows and audit. Live (OpenAI + Tavily, no email provider connected): SpotDraft → primary Madhav Bhagat (CTO and Co-Founder, 93) from its own site; Spyne → primary Jatin Jain (CTO, 93). The live run found three bugs, now fixed: a CMO was offered as an alternative, COO was treated as adjacent, and Spanish titles (Spyne serves Spanish to this network even with `Accept-Language: en`) were not recognised.

**Known limitations:**
* Intent is a single model call and varied on repeat runs (Spyne: high 80, then low 30, with coverage 0.8 vs 0.45). This variation comes mostly from extraction. Intent only orders the queue, but it should get the same sampling as ICP if it starts to drive decisions.
* Email discovery was not exercised live, because no Hunter or Apollo key is connected. Adapters follow the providers' documented APIs and are covered by fake-provider tests.
* No MX/DNS check of our own: the sandbox has no DNS and providers already report MX/SMTP results.


## Milestone 4 review notes (completed)

**Built:**
* **Approved claims** (`product_claims`): seeded empty. Drafting is refused until an admin enters at least one Sprinto statement and a sender name (Settings → Outreach / Approved claims). Drafts may describe Sprinto only with these statements.
* **Agent 8, personalisation brief** (`drafting/agent.py::build_brief`): built in code, not by the model. It takes up to six verified, company-specific facts (confidence ≥ 0.5), puts the intent trigger's evidence first, and adds a role angle. With no usable evidence no draft is written, because a generic email would miss the bar.
* **Agent 9, drafting**: the model writes subject, greeting and message, listing every claim with its E#/P# source. A separate judge call picks rubric anchors. Code scores the rest (`drafting/quality.py`): grounding, numbers, clichés, hype, fake personalisation, compliance assumptions, near-duplicates across the campaign, length, a single CTA, greeting name. Below 90 or with a hard failure it retries up to twice with the failures as feedback, then hands the draft to a person with everything shown. Every attempt is an immutable `draft_versions` row (DB trigger).
* **Agent 10, human review**: Review Studio queue and detail page with versions, quality breakdown, hard failures, claims with sources, brief with quoted evidence, and recipient check. A person can approve, edit, regenerate with an instruction, change recipient, reject or revoke. An approval binds to the version's sha256 of `{to, subject, body}`. Any edit, regeneration or recipient change creates a new version, so the old approval no longer matches. Approving hard failures or an unverified (catch-all/risky/unknown) address needs a written reason. Invalid, suppressed or missing addresses cannot be approved. Concurrency: `base_version_id` checks and row locks.

**Verified:** 159 backend tests. Live (OpenAI + Tavily, eval DB, the case brief's own one-line product description as the only approved statement): SpotDraft → three attempts, quality 76.8 → 87 → 93. The judge and code caught unsupported claims in v1 and v2, and v3 passed. The live run found one bug, now fixed: a contact with no address yet was flagged `wrong_recipient` on every attempt, which wasted the retries. A missing address is now left to the recipient gate.

**Known limitations:**
* Spyne produced no decision-maker on this run (it found two on the previous one), so no draft. People extraction still varies between runs on sites that serve another language.
* Problem relevance often lands on "plausible link" (8/15) when the evidence is product work rather than a stated compliance need. That is a fair score, not a bug.

## Milestone 5 review notes (completed)

**Built:**
* **Google connection** (`providers/google.py`): one OAuth consent for gmail.send, gmail.readonly, calendar.freebusy and calendar.events. The client ID/secret and refresh token are encrypted. The OAuth `state` is a signed JWT bound to the admin and workspace that started it. Changing the OAuth client drops the stored consent.
* **Agent 11, sending** (`outreach/send.py`): the only send path. It re-checks everything at send time: the approval hash of the current version, the recipient gate (an unverified address needs the approval's recorded reason), suppression of address or domain, thread state for follow-ups, the daily limit in the workspace time zone, and the connected mailbox. The outbound row and its idempotency key `sha256("send:" + version_id)` and RFC Message-ID are committed *before* Gmail is called. A repeat click returns the same message. A send interrupted mid-call is never resent blindly: the mailbox sync looks it up by `rfc822msgid:` and marks it sent or failed. Messages carry `List-Unsubscribe`. Follow-ups go in the same thread with `In-Reply-To`/`References`.
* **Mailbox sync** (Celery beat, every 5 min, or Sync now): new messages in open threads, emails a person wrote directly in Gmail (recorded, not classified), bounce notices matched to our recipients, and reconciliation of interrupted sends.
* **Agent 12, replies** (`outreach/replies.py`): quoted history is stripped. Rules decide bounces, auto-replies and out-of-office (with a written return date), and explicit opt-outs (including a short "no thanks"). The model classifies the rest, and its quotes must appear verbatim. Confidence < 0.6 or no verifiable quote → a person. Actions are fixed in code:
  * Opt-out: suppress at once, stop all follow-ups. A person's relabel cannot undo this.
  * Bounce: address invalid and suppressed.
  * Out-of-office: follow-ups postponed past the return date.
  * Interested or meeting request: follow-ups stop, thread goes to scheduling (M6).
  * Question, referral, not now or unclear: a person handles it.
  * With no model connected, a person reads every reply.
* **Agent 13, follow-ups** (`outreach/followups.py`): scheduled when the first email is sent (default +3 and +7 days, moved to a working day at 10:30 local). When due, and only while the thread is active, the address is not suppressed and the previous step is settled, a follow-up is drafted into Review Studio. It is not sent. Drafting uses its own prompt (new angle, 25–90 words, final step says so), keeps the subject, and adds the hard failure `repeats_previous`.
* UI: Connect Google account (with the redirect URI to register), Send button with every blocking reason, Conversations list and thread view (quotes, actions, label correction, close), Follow-ups page, mailbox bar (sent today / limit, last sync, unknown outcomes).
* Compose: `worker` and `beat` services.

**Verified:** 174 backend tests with a fake Gmail:
* send only after approval; once per version
* edit blocks send; suppression, daily limit and Gmail refusal (retry allowed)
* interrupted send reconciled, not resent
* opt-out suppresses and cannot be relabelled away
* model labels keep only verified quotes; low confidence goes to a person; no model → a person
* out-of-office postpones; bounce marks the address invalid, only once
* follow-up drafted, approved and sent in-thread; a later reply cancels step 2; a repeated first email is flagged
* OAuth state forgery refused; connect flow end to end

**Not verified live:** no Google OAuth client is available in this environment, so Gmail and Calendar calls follow Google's documented REST API but have not been run against a real mailbox. Connect one on the Integrations page to try it; the connection test reads the mailbox profile and sends nothing.

## Milestone 6 review notes (completed)

**Built:**
* **Meeting rules** (`scheduling/rules.py`): 30 minutes, Monday–Friday, 10:00–18:00 Asia/Kolkata, a gap of at least 5 minutes (default 15) on both sides so meetings are never back to back, a minimum notice (12 h) and a look-ahead window (10 days). Admins change them in Settings. Each rule gives a plain reason when a time breaks it.
* **Agent 14, scheduling** (`scheduling/service.py`):
  * Free slots come from Google free/busy, plus our own booked meetings and the times already offered to other prospects. One slot per day is offered first (late morning if possible), so the choice spans days.
  * "Offer times" creates a scheduling email listing the slots. It is an ordinary draft: it needs approval in Review Studio and goes out through the same guarded send path.
  * When the prospect replies, the reply classifier gets the offered times and may say which one was accepted, with a verbatim quote. It never books by itself; the thread shows "Book accepted time".
  * Booking re-checks the thread state, every rule and live free/busy, then commits a `booking` row with key `sha256("meeting:" + thread + ":" + start)` before calling Calendar. A double click returns the same meeting. An interrupted call is found again through the event's private `sgos_key` property, never created twice.
  * The event has a Meet link and invites the prospect. When booked, follow-ups stop and the thread and company move to "meeting booked". Cancelling deletes the event and puts the thread back to "interested". If the prospect declines, the mailbox sync sees it and the thread needs attention.
* **Agent 15, CRM** (`crm/outbox.py`, `crm/sync.py`, `providers/crm.py`): events are written to `crm_outbox` in the same transaction as the change they describe, so a CRM outage never blocks outreach. A worker delivers them every 2 minutes, in order per company. A failed event blocks later events for that company until it is retried; retries back off as 2^attempts minutes, up to 5 tries. The Twenty adapter finds or creates the company (by domain), the person (by email) and one opportunity per company. It moves the opportunity stage (contacted → NEW, replied → SCREENING, meeting → MEETING; mappable in config) and adds a note for each event. IDs are kept in `crm_links`.
* UI: Scheduling card on each conversation (offer times, book the accepted, listed or a custom time, cancel), Meetings page (upcoming/past, times offered, calendar-disconnected state), meeting rules in Settings, CRM sync panel on Integrations (counts, errors, retry, deliver now).

**Verified:** 184 backend tests with a fake Calendar and fake Twenty HTTP:
* rules reject weekends, out-of-hours, short notice, busy and back-to-back times
* free slots spread across days
* offer → approve → send → accepted reply → book → CRM events in order
* a time taken after it was offered is refused at booking
* an interrupted booking is recovered, not duplicated
* cancel and decline
* opted-out threads cannot be scheduled
* settings validation
* CRM outbox ordering, link reuse and retry
* Twenty request shapes

**Not verified live:** no Google OAuth client or Twenty instance is available here. The Calendar and Twenty calls follow their documented REST APIs. Connect both on the Integrations page to try them.

## Milestone 7 review notes (completed)

**Built:**
* **Agent 16, learning** (`services/learning.py`): when a person approves a draft they edited, the agent's version and the approved one are compared. There is no model in this step. The comparison looks at length, the subject line, the opening, the closing ask, and phrases deleted.
  * A rule is proposed only when the same edit appears for 3 different companies. Its wording comes from a template filled with those real examples, and the page shows them.
  * Nothing is used until a person activates the rule, and they may reword it first. Each draft version records the rules it was written with, and Review Studio lists them.
  * Rules are versioned: revise, retire, restore an older version, reject. A rejected rule returns only with 3 new examples. A learning error can never block an approval.
* **Analytics** (`services/analytics.py`, `/analytics` page) are computed from the workspace's records on request:
  * funnel from import to meeting, with step conversion
  * reply, interest, meeting, bounce and opt-out rates (shown as "—" when nothing was sent)
  * weekly sends, replies and meetings
  * drafting quality and edit rate
  * per-campaign results and provider usage
* **Hardening:**
  * per-session write limits (Redis, with a local fallback) and a tighter limit for costly calls
  * API security headers, plus a CSP and security headers on the web app
  * a daily retention job
  * right to erasure, with a narrowly scoped database exception to version immutability and a hashed suppression entry
  * a security review (docs/08)
* **Evaluation harness** (`evals/run_reply_eval.py`, `evals/export_reply_labels.py`): measures the reply classifier against replies a person labelled. It reports accuracy, how many replies went to a person, a confusion table, and missed or false opt-outs. No sample data ships with it; the natural source is the label corrections made in Conversations. `run_calibration.py` remains the ICP/people/drafting evaluation.

**Verified:** 200 backend tests. They cover:
* edit signals
* the 3-company threshold
* unchanged approvals and scheduling drafts teaching nothing
* activate, reword, revise, rollback, retire and reject through the API, with audit entries
* drafting using and recording only active rules
* approve → example
* analytics on an empty workspace (nulls, no zeros invented) and on a real send → reply → booking flow
* write and expensive rate limits
* security headers
* the purge keeping evidence
* erasure everywhere, with hashed suppression still blocking
* a second workspace can see or change nothing
* the erasure flag not unlocking ordinary edits

The rules-only path of the reply evaluation was dry-run against a temporary eval database, which was then dropped. The new pages were rendered in a production build with no console errors under the CSP.

**Not done / limits:**
* OpenTelemetry/Sentry/LangSmith hooks are not wired. Logs are structured JSON, and runs, usage and the audit trail cover tracing inside the app.
* The reply evaluation has not been run with the model, because there are no human-labelled replies yet. It needs real replies first.
