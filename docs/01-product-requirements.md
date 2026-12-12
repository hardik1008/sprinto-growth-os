# 01 — Product Requirements Document

**Product:** Sprinto Growth OS
**Positioning:** An evidence-driven AI revenue-intelligence and outbound-automation platform for Sprinto's Growth Lead.
**Status:** Draft v1 (written before Milestone 1)

> **Update:** the case PDF and whiteboard were supplied after M1; see `11-case-reconciliation.md` for the changes they drive.
>
> **Original note.** The brief references a *Sprinto AI Agent Development case PDF* and a *whiteboard process diagram*. Neither file was present in the project folder when this document was written. This PRD is derived from the written master instruction only. When the PDF and diagram are supplied, they must be reconciled against this document and any conflicts resolved in favour of the PDF/diagram (see `09-milestone-plan.md` → Open questions).

---

## 1. Problem

Every Monday the Growth Lead receives 8–15 company websites. For each one they manually:

1. Judge whether the company fits Sprinto's ICP (B2B SaaS, ~Series A–C, compliance pressure from enterprise buyers).
2. Find the right decision-maker and their professional email.
3. Research that person and the company's current situation.
4. Write a personalised first-touch email, then re-edit it — repeatedly correcting the same mistakes.
5. Send, track replies, follow up, book a 30-minute intro call, and update the CRM.

Research is slow and inconsistent, the reasoning behind a choice is not recorded, the same edits are made again and again, and operational tasks (follow-ups, scheduling, CRM hygiene) consume time that should go to conversations.

## 2. Goals

| # | Goal | Measured by |
|---|------|-------------|
| G1 | Cut research + drafting time per company substantially while keeping quality | Time from intake to review-ready draft; human edit rate |
| G2 | Make every recommendation explainable and evidence-backed | Evidence completeness per assessment; % of claims with a source |
| G3 | Keep a human in control of every outbound first touch | 100% of first-touch sends carry a valid approval bound to a content hash |
| G4 | Never contact the wrong person, an opted-out person, or the same person twice by accident | Duplicate-action rate = 0; opt-out compliance = 100% |
| G5 | Learn from the Growth Lead's edits without silent model drift | Rules are human-approved, versioned and reversible |

## 3. Non-goals (v1)

- Fully autonomous sending without human approval of first touches.
- Bulk cold-email at volume (this is a 8–15 companies/week precision workflow, not a spray tool).
- Scraping logged-in sources (e.g. LinkedIn behind auth) or any source whose terms forbid automated access.
- Model fine-tuning. Learning happens through reviewed, versioned prompt rules.
- A demo mode or sample data. **The application only ever shows real records** (see §7).

## 4. Users and roles

| Role | Description | Key permissions |
|------|-------------|-----------------|
| Owner | Workspace creator | Everything, incl. integrations, members, retention |
| Admin | Ops / RevOps | Integrations, settings, members (not ownership transfer) |
| Growth Lead | Primary operator | Campaigns, research, review/approve, send, conversations, meetings, learning-rule approval |
| Reviewer | Second pair of eyes | Read everything, comment, approve drafts if granted |
| Viewer | Read-only | Read everything except credentials |

## 5. Core user journeys

1. **Weekly intake.** Paste URLs or upload CSV/Excel → see normalised, deduplicated domains and rejected rows with reasons → start research.
2. **Company dossier.** Open a company → see ICP score and buying-intent score, each criterion clickable to its evidence (quote, URL, dates, reliability) and a clear separation between facts and inferences.
3. **Decision-maker selection.** See the chosen primary contact, why they were chosen (score breakdown), alternatives, and email verification status (verified / risky / catch-all / unknown / invalid / suppressed).
4. **Review studio.** For each draft: research, scores, contact, evidence, draft, quality breakdown, hard-failure flags → approve / edit-and-approve / reject / regenerate / change recipient. Approval is bound to the exact content hash.
5. **Conversations.** Thread view with reply classification, confidence and recommended next action; opt-outs halt all outreach instantly.
6. **Follow-ups.** Scheduled follow-ups awaiting approval; automatic cancellation on stop conditions.
7. **Meetings.** Real free slots (Mon–Fri, 10:00–18:00 Asia/Kolkata, 30 min, buffers, no back-to-back), agreement detection, booking after re-checking availability.
8. **Learning lab.** Diff of original vs edited drafts, proposed rules with ≥3 independent supporting edits, approve/version/roll back.
9. **Audit trail.** Every agent run and every external action is inspectable as a timeline.

## 6. Functional requirements (summary — detail in `04-agent-workflow.md`)

16 specialist agents: Intake, Company Research, Evidence Validation, ICP Qualification, Buying Intent, Decision-Maker Discovery, Email Discovery & Verification, Personalisation, Drafting, Human Review, Execution, Reply Intelligence, Follow-up, Meeting Scheduling, CRM, Learning.

Scoring rubrics are specified in `07-scoring-rubrics.md`.

## 7. Absolute data-integrity requirements ("Rule Zero")

The application must display only (1) records supplied by the user, (2) information from connected integrations, (3) verified processing results, and (4) clearly labelled derived calculations over genuine records.

Concretely, the codebase must never contain seeded companies, contacts, emails, research, scores, threads, meetings, CRM records or statistics; never substitute mock responses for failed integrations; never simulate progress. Empty → polished empty state. Disconnected → disconnected state. Failure → the real error. No evidence → "insufficient evidence". Test fixtures exist only inside the isolated test suite and test database.

## 8. Non-functional requirements

| Area | Requirement |
|------|-------------|
| Explainability | Every score decomposes to criteria → evidence → source URL + excerpt |
| Reliability | Idempotent external actions; resumable agent runs; retries with backoff; no duplicate sends/events |
| Security | Encrypted provider credentials; OAuth for Google; RBAC; secrets never reach the browser; scraped content treated as untrusted |
| Privacy | Minimal personal data; retention policies; suppression list honoured globally |
| Cost | Per-provider usage + cost tracking; workspace budgets; free/open-source first |
| Performance | Research of one company completes in minutes, runs in background, UI never blocks |
| UX | Premium light enterprise UI; restrained amber/green accents; excellent empty states |

## 9. Success metrics (only reported once measured)

ICP precision, evidence completeness, source freshness, contact relevance, email factual accuracy, human approval rate, human edit rate, duplicate action rate, opt-out compliance, meeting booking success, cost per researched company. No accuracy claim is made in the product or docs until a golden evaluation set has been run (see `09-milestone-plan.md` M7).
