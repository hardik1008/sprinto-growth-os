# 11 — Reconciliation with the Case PDF and Whiteboard

Sources: *"The Monday List"* case study (Masters' Union PGP AIAS, AI Agent Development, 2 pages) and the whiteboard process photo, both supplied after Milestone 1. Where they conflict with the earlier written brief, they take precedence (PRD source-of-truth note).

## 1. What the case confirms
| Case statement | Where it is covered |
|---|---|
| 8–15 company websites every Monday; 15–20 min per company by hand | Agent 1 intake; target is review-ready drafts without manual research |
| "Decide what a good fit looks like in terms you could check on a public page … defend that decision" | Evidence-anchored ICP rubric; every criterion links to a quoted source |
| "Who would care … not always the person with the nearest title" | Decision-maker score weights *problem ownership* (35) above seniority (15) |
| "Say something that could not have been sent to anyone else on the list" | **New:** cross-draft uniqueness check (§3.4) |
| Friday emails are worse than Monday's (fatigue) | The same rubric and quality gate run on every draft, whatever position it has in the list |
| Replies: interested, no, silence, out-of-office, one-word answers, wrong-product questions | Agent 12 classes (incl. `ambiguous`, `wrong_product`, `out_of_office`) |
| 30-min calls, weekdays 10:00–18:00 IST, never back-to-back | Agent 14 rules |
| Calendar invite + update status in "Sprinto's CRM" | Agents 14–15. The CRM product is still unnamed (Q3) |
| Same edits repeatedly: generic opening, pitch too early, ask too long | Agent 16 edit categories; rubric dimensions *Opening*, *Sprinto positioning*, *CTA* |
| "I will read every email before it goes" | Mandatory, hash-bound human approval |

## 2. What the whiteboard adds or changes

**ICP signals named on the board:**
* company size and employee count
* indication of expiring compliance
* hiring for compliance or security roles
* looking to raise funds
* B2B SaaS, Series A–C
* industries: BFSI, Healthcare, Defence, HRTech, DeepTech
* US clients or government clients
* news of a potential enterprise client

| Whiteboard item | Change |
|---|---|
| Industries: **BFSI, Healthcare, Defence, HRTech, DeepTech** | ICP *Industry relevance* anchors rewritten to this list (07 §1) |
| **US clients / Government clients** | Added as full-score anchors of *Enterprise exposure*. US-client evidence also counts toward the intent signal *International expansion* |
| **Indication of expiring compliance** | New full-score anchor in intent *Audit preparation*: a certificate or report whose validity or period ends within 6 months (e.g. an ISO 27001 "valid until" date on the trust page) |
| **Looking to raise funds** | Intent *Funding / growth trigger* now includes public signs of an active raise, not only a closed round |
| **News of potential enterprise client** | Already in *Enterprise customer activity*; news sources are now named explicitly |
| Find decision-maker via **Apollo/Hunter** + **Rubric** | Confirms ADR-0009. Apollo and Hunter are the primary enrichment providers, and the contact rubric is unchanged |
| **HitL ↔ Dashboard**, Approve → Trigger email; **Reject → back to Draft** | Matches Review Studio. *Reject* now also offers *regenerate with reason*, closing the loop on the board |
| Trigger email via **"Resend / OAuth"** | **Gmail OAuth chosen.** Resend's Acceptable Use Policy prohibits cold outreach and requires recipients to have opted in, so it cannot carry first-touch prospecting email (ADR-0010 updated) |
| **No reply (within 3 days) → Follow-up** | First follow-up default changed from 4 to **3 business days**. Second stays at +7, and both remain configurable |
| Reply → **Not interested → Send a case study** | A *soft* no ("not now", "not a priority") can produce **one** case-study follow-up draft. It needs human approval and uses only case studies from a library the user supplies. A *hard* no, an unsubscribe or a complaint never triggers this (§3.2) |
| Reply → **Unsure** | Low-confidence or ambiguous replies go to the human queue, with a suggested clarifying reply |
| Reply → **Interested → Send time slots → Check calendar** | Agent 14 as specified |
| **Target: ₹1 Cr / month** | Optional workspace revenue/pipeline target in Settings. The Command Centre shows progress only against real CRM or meeting data, and shows nothing until a target is set |
| **Sources → Research to find companies that fit ICP → List of 10 companies** | The board suggests the agent might also *source* companies, whereas the case says the list arrives each Monday. Kept as a later, optional **Agent 0: Prospect sourcing** (search plus the same ICP rubric), not part of M2. Needs confirmation (Q9) |
| Agent table header **Actor · Trigger · Input · Context · Processing · AI · Output** | Adopted as the summary format in §4 |

## 3. Resulting rule changes

### 3.1 Industry anchors (ICP, 5 pts)
Full points (5): BFSI (fintech, banking, insurance, lending software), Healthcare/healthtech, Defence, HRTech/payroll, DeepTech (AI/ML, data infrastructure, security).
Partial (3): other B2B SaaS that handles customer data.
Low (1): low data sensitivity.

### 3.2 Reply handling after "not interested"
```
hard_no | unsubscribe | complaint  → stop cadence; unsubscribe/complaint → suppression list
soft_no ("not now", "maybe next quarter", "no budget yet")
        → one case-study follow-up draft → human approval → send → stop
```
`not_interested` is split into `not_interested_hard` and `not_interested_soft`. When classifier confidence is below 0.7, the reply is treated as hard (safety default).

### 3.3 Follow-up cadence
Defaults: +3 business days, then +7 business days (Asia/Kolkata calendar), then stop. Configurable per workspace.

### 3.4 Uniqueness check (from "could not have been sent to anyone else")
Before review, every draft is compared with the other drafts in the same campaign:
* Sentences with high similarity (shingled Jaccard ≥ 0.6) to another company's draft, excluding the sign-off and the approved positioning line, are flagged as *generic*.
* A draft whose opening is generic loses the *Opening* points.
* If no personalised claim is unique to this company, it is a hard failure (*fake/insufficient personalisation*).

### 3.5 Case-study library
New admin-managed library in Settings: title, customer (as Sprinto publicly names them), URL and one-line summary. It is seeded empty, and only these entries can be cited in emails.

## 4. Agent summary in the whiteboard format

| Agent | Actor | Trigger | Input | Context | Processing | AI | Output |
|---|---|---|---|---|---|---|---|
| 1 Intake | Growth Lead | Monday list arrives | URLs / CSV / XLSX | Workspace companies, suppression list | Normalise, PSL validation, dedupe | — | Campaign, companies, intake report |
| 2–3 Research & evidence | System | Campaign started | Company domain | Robots rules, source weights | Crawl official pages, search news, verbatim-anchor check | Claim extraction | Evidence with source, excerpt, dates, reliability |
| 4 ICP | System | Evidence ready | Evidence | ICP rubric, gates | Score = anchor × evidence factor; gates | Anchor selection with citations | ICP score + decision |
| 5 Intent | System | Evidence ready | Evidence | Intent rubric, freshness | Signal scoring | Signal mapping | Intent score + signals |
| 6 Decision-maker | System | Company qualified | Leadership pages, Apollo/Hunter | Contact rubric | Candidate scoring | Role/ownership reading | Primary + alternatives |
| 7 Email | System | Contact chosen | Name, domain | Suppression list | Finder chain → verifier → status mapping | — | Email + verification status |
| 8–9 Personalise & draft | System | Verified contact | Evidence, brief | Learning rules, approved claims, case studies | Rubric, uniqueness check, hard-failure gates | Drafting + judge | Versioned draft + quality report |
| 10 Review (HitL) | Growth Lead | Draft ready | Draft + dossier | Dashboard | Approve / edit / reject → regenerate | — | Hash-bound approval |
| 11 Send | System | Approval | Approved version | Gmail OAuth, limits | Deterministic send guard, idempotency | — | Sent message + thread id |
| 12 Replies | System | New inbound message | Thread | Classes, confidence rules | Rule pre-classifier → LLM | Classification | Label + action (slots / case study / stop / human) |
| 13 Follow-up | System | 3 business days without reply | Thread | Cadence, stop conditions | Re-check thread before send | Draft follow-up | Follow-up draft → approval |
| 14 Meetings | System | Interested reply | Thread, calendar | 30 min, Mon–Fri 10–18 IST, buffers | Free/busy → offer → parse → re-check → book | Time parsing | Calendar event + invite |
| 15 CRM | System | Any status change | Entity change | Configured CRM | Outbox → sync with retries | — | CRM record + sync log |
| 16 Learning | Growth Lead (approves) | Edited approval | Original vs edited | Edit categories | ≥3 independent recurrences → proposal | Edit labelling | Versioned, reversible rule |

## 5. New open questions
* **Q9** Should the system also *find* companies (whiteboard "Sources → List of 10 companies"), or only process the Monday list (case)?
* **Q10** Who is the sender? The case is a course case study. Sending real outreach that "carries Sprinto's name" requires Sprinto's authorisation and a mailbox Sprinto controls. The send guard therefore requires a connected mailbox, and an owner must confirm in Settings that sending from it is authorised.
* **Q11** Is "Target: 1 Cr / month" a pipeline target, a revenue target, or a meetings target?
