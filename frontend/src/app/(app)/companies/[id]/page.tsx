"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle, ArrowLeft, Pencil, CheckCircle2, ExternalLink, FileSearch, Gauge, Globe, Loader2, Microscope, Search,
  ShieldAlert, Target, Users, X, XCircle,
} from "lucide-react";
import { api } from "@/lib/api";
import type { CompanyDetail, Evidence, IcpAssessment, IcpCriterion, ResearchDocument } from "@/lib/types";
import { cn, formatDate, formatDateTime, humanize } from "@/lib/format";
import { useSession, can } from "@/lib/session";
import { Card, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { CompanyStatusBadge, RunStatusBadge } from "@/components/ui/status";
import { DecisionBadge, flagMeta } from "@/components/features/icp";
import { ContactRow, EmailBadge, IntentCard } from "@/components/features/contacts";

const TAG_LABELS: Record<string, string> = {
  b2b_saas: "B2B model", growth_stage: "Stage", compliance_urgency: "Compliance", enterprise_exposure: "Enterprise",
  org_scale: "Scale", security_hiring: "Security hiring", industry: "Industry", growth_signals: "Growth",
  competitor_signal: "Competitor", acquisition_or_shutdown: "M&A / shutdown",
};

function hostOf(url: string | null) {
  if (!url) return "";
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; }
}

function ScorePlaceholder({ icon, title, max, children }: { icon: React.ReactNode; title: string; max: number; children: React.ReactNode }) {
  return (
    <Card className="p-5">
      <div className="flex items-center gap-2 text-[13px] font-medium text-muted [&_svg]:size-4">{icon}{title}</div>
      <div className="mt-4 flex items-baseline gap-1.5">
        <span className="font-display text-[40px] leading-none text-line-strong">—</span>
        <span className="text-[13px] text-faint">/ {max}</span>
      </div>
      <p className="mt-3 text-[12px] leading-relaxed text-muted">{children}</p>
    </Card>
  );
}

function IcpScoreCard({ a }: { a: IcpAssessment }) {
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-[13px] font-medium text-muted"><Target className="size-4" />ICP fit</div>
        <DecisionBadge decision={a.decision} />
      </div>
      <div className="mt-4 flex items-baseline gap-1.5">
        <span className="tabular font-display text-[40px] leading-none text-ink">{a.score.toFixed(1)}</span>
        <span className="text-[13px] text-faint">/ 100</span>
      </div>
      <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-black/[0.05]" aria-hidden>
        <div className="h-full rounded-full bg-amber-500" style={{ width: `${a.score}%` }} />
      </div>
      <p className="mt-3 text-[12px] leading-relaxed text-muted">
        Evidence covers <span className="tabular font-medium text-ink-2">{Math.round(a.coverage * 100)}%</span> of the rubric
        ({a.known_max} of 100 points); unknown criteria are not counted as zero. Assessed {formatDateTime(a.created_at)}
        {a.model ? <> with <span className="font-mono text-[11px]">{a.model}</span></> : null} · v{a.version}.
      </p>
      {a.samples.length > 1 && (
        <div className="mt-3 border-t border-line pt-3">
          <p className="text-[12px] text-muted">
            Median of {a.samples.length} independent scoring samples:{" "}
            {a.samples.map((s, i) => (
              <span key={i} className="tabular font-medium text-ink-2">
                {i > 0 && " · "}{s.error ? "failed" : s.score?.toFixed(1)}
              </span>
            ))}
          </p>
        </div>
      )}
      {a.flags.length > 0 && (
        <ul className="mt-3 space-y-1.5">
          {a.flags.map((f) => (
            <li key={f} className="rounded-md bg-amber-50 px-2.5 py-1.5 text-[12px] leading-relaxed text-amber-800">
              <span className="font-medium">{flagMeta[f].label}.</span> {flagMeta[f].help}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function CriteriaTable({ a, onSelect, selected }: { a: IcpAssessment; onSelect: (c: IcpCriterion | null) => void; selected: string | null }) {
  return (
    <ul className="divide-y divide-line">
      {a.criteria.map((c) => {
        const known = c.status === "known";
        const active = selected === c.key;
        return (
          <li key={c.key} className={cn("px-5 py-3.5", active && "bg-amber-50/50")}>
            <div className="flex items-start justify-between gap-4">
              <div className="min-w-0">
                <p className="text-[13.5px] font-medium text-ink">{c.label}</p>
                <p className="mt-0.5 text-[12.5px] text-muted">{known ? c.anchor_label : (c.note ?? "Unknown")}</p>
              </div>
              <div className="shrink-0 text-right">
                {known ? (
                  <span className="tabular text-[14px] font-semibold text-ink">{c.score?.toFixed(1)}<span className="font-normal text-faint"> / {c.max}</span></span>
                ) : (
                  <Badge>Unknown · {c.max} pts</Badge>
                )}
              </div>
            </div>
            {known && (
              <div className="mt-2 h-1 w-full overflow-hidden rounded-full bg-black/[0.05]" aria-hidden>
                <div className="h-full rounded-full bg-ink/70" style={{ width: `${((c.score ?? 0) / c.max) * 100}%` }} />
              </div>
            )}
            {c.rationale && <p className="mt-2 text-[12.5px] leading-relaxed text-ink-2">{c.rationale}</p>}
            {known && c.note && <p className="mt-1 text-[12px] text-amber-700">{c.note}</p>}
            {c.evidence_ids.length > 0 && (
              <button onClick={() => onSelect(active ? null : c)} className="mt-2 inline-flex items-center gap-1 text-[12px] font-medium text-amber-700 hover:text-amber-800">
                <Search className="size-3" />{active ? "Show all evidence" : `Show ${c.evidence_ids.length} cited source${c.evidence_ids.length === 1 ? "" : "s"}`}
              </button>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function Gates({ a }: { a: IcpAssessment }) {
  const triggered = a.gates.filter((g) => g.triggered);
  const info = a.gates.filter((g) => !g.triggered);
  return (
    <div className="space-y-2 px-5 py-4">
      {triggered.length === 0 ? (
        <p className="flex items-center gap-2 text-[13px] text-ink-2"><CheckCircle2 className="size-4 text-green-600" />No rejection or review gate triggered.</p>
      ) : triggered.map((g) => (
        <p key={g.key} className={cn("flex items-start gap-2 rounded-lg px-3 py-2 text-[13px]", g.kind === "reject" ? "bg-red-50 text-red-700" : "bg-amber-50 text-amber-800")}>
          {g.kind === "reject" ? <XCircle className="mt-0.5 size-4 shrink-0" /> : <AlertTriangle className="mt-0.5 size-4 shrink-0" />}
          <span><span className="font-medium">{g.kind === "reject" ? "Rejected" : "Review"}:</span> {g.detail}</span>
        </p>
      ))}
      <ul className="pt-1 text-[12px] text-muted">
        {info.map((g) => <li key={g.key} className="py-0.5">· {humanize(g.key)} — {g.key === "existing_customer" ? g.detail : "not triggered"}</li>)}
      </ul>
    </div>
  );
}

function EvidenceItem({ e }: { e: Evidence }) {
  return (
    <li className="px-5 py-4">
      <div className="flex items-start justify-between gap-3">
        <p className="text-[13.5px] font-medium text-ink">{e.claim}</p>
        <span className="tabular shrink-0 text-[12px] text-muted" title="confidence = reliability × freshness × verbatim">conf. {e.confidence.toFixed(2)}</span>
      </div>
      <blockquote className="mt-2 border-l-2 border-amber-300 pl-3 text-[12.5px] italic leading-relaxed text-ink-2">“{e.excerpt}”</blockquote>
      <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[12px] text-muted">
        {e.source_url && (
          <a href={e.source_url} target="_blank" rel="noopener noreferrer nofollow" className="inline-flex items-center gap-1 font-medium text-ink-2 hover:text-amber-700">
            {hostOf(e.source_url)}<ExternalLink className="size-3" />
          </a>
        )}
        <span>{e.category_label ?? humanize(e.source_category)} · reliability {e.reliability.toFixed(2)}</span>
        {e.verbatim_verified
          ? <Badge tone="green">Excerpt verified</Badge>
          : <Badge tone="red">Excerpt not found in source</Badge>}
        {e.claim_type === "inference" && <Badge tone="amber">Inference</Badge>}
        <span>{e.published_at ? `Published ${formatDate(e.published_at)}` : "Undated"} · retrieved {formatDate(e.retrieved_at)}</span>
      </div>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {e.criterion_tags.map((t) => <span key={t} className="rounded-md bg-black/[0.04] px-1.5 py-0.5 text-[11px] text-muted">{TAG_LABELS[t] ?? humanize(t)}</span>)}
      </div>
    </li>
  );
}

function EvidencePanel({ evidence, filter, onClear }: { evidence: Evidence[]; filter: IcpCriterion | null; onClear: () => void }) {
  const [tab, setTab] = useState<"facts" | "weak">("facts");
  const ids = filter ? new Set(filter.evidence_ids) : null;
  const facts = evidence.filter((e) => e.is_fact);
  const weak = evidence.filter((e) => !e.is_fact);
  const shown = ids ? evidence.filter((e) => ids.has(e.id)) : tab === "facts" ? facts : weak;
  return (
    <Card id="evidence">
      <CardHeader
        title="Evidence"
        description="Every claim with its source, a quoted excerpt checked against the page, dates and reliability."
        action={filter ? (
          <Button size="sm" variant="secondary" onClick={onClear}><X className="size-3.5" />{filter.label}</Button>
        ) : (
          <div className="flex rounded-lg border border-line p-0.5 text-[12px]">
            {([["facts", `Facts · ${facts.length}`], ["weak", `Inferences & weak signals · ${weak.length}`]] as const).map(([k, label]) => (
              <button key={k} onClick={() => setTab(k)} className={cn("rounded-md px-2.5 py-1 font-medium", tab === k ? "bg-ink text-white" : "text-muted hover:text-ink")}>{label}</button>
            ))}
          </div>
        )}
      />
      {shown.length === 0 ? (
        <div className="flex flex-col items-center px-6 py-12 text-center">
          <FileSearch className="mb-3 size-6 text-faint" />
          <p className="text-[14px] font-medium text-ink">{tab === "facts" ? "No verified facts" : "No weak signals"}</p>
          <p className="mt-1 max-w-sm text-[13px] text-muted">Only claims with confidence ≥ 0.5 (reliable source, fresh, excerpt found verbatim) count as facts.</p>
        </div>
      ) : (
        <ul className="divide-y divide-line">{shown.map((e) => <EvidenceItem key={e.id} e={e} />)}</ul>
      )}
    </Card>
  );
}

function Sources({ docs }: { docs: ResearchDocument[] }) {
  const [open, setOpen] = useState(false);
  const ok = docs.filter((d) => !d.error).length;
  const list = open ? docs : docs.slice(0, 6);
  return (
    <Card>
      <CardHeader title="Sources" description={`${ok} of ${docs.length} retrieved`} />
      <ul className="divide-y divide-line">
        {list.map((d) => (
          <li key={d.id} className="px-5 py-2.5 text-[12.5px]">
            <div className="flex items-center gap-2">
              {d.origin === "search" ? <Search className="size-3.5 shrink-0 text-faint" /> : <Globe className="size-3.5 shrink-0 text-faint" />}
              <a href={d.final_url ?? d.url} target="_blank" rel="noopener noreferrer nofollow" className="min-w-0 truncate text-ink-2 hover:text-amber-700" title={d.final_url ?? d.url}>
                {d.title || (d.final_url ?? d.url).replace(/^https?:\/\//, "")}
              </a>
            </div>
            <p className={cn("mt-0.5 pl-5.5 text-[11.5px]", d.error ? "text-red-600" : "text-muted")}>
              {d.error ?? `${d.category_label ?? humanize(d.source_category)} · ${d.reliability.toFixed(2)}${d.fetch_method === "search_snippet" ? " · snippet only" : ""}`}
            </p>
          </li>
        ))}
      </ul>
      {docs.length > 6 && (
        <button onClick={() => setOpen(!open)} className="w-full border-t border-line py-2 text-[12px] font-medium text-muted hover:text-ink">{open ? "Show fewer" : `Show all ${docs.length}`}</button>
      )}
    </Card>
  );
}

export default function CompanyDossierPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const session = useSession();
  const [filter, setFilter] = useState<IcpCriterion | null>(null);
  const q = useQuery({
    queryKey: ["company", id],
    queryFn: () => api<CompanyDetail>(`/companies/${id}`),
    refetchInterval: (query) => (query.state.data?.active_run || query.state.data?.active_people_run ? 2500 : false),
  });
  const router = useRouter();
  const draft = useMutation({
    mutationFn: () => api<{ draft_id: string; created: boolean }>(`/companies/${id}/drafts`, { method: "POST" }),
    onSuccess: (r) => router.push(`/review/${r.draft_id}`),
  });
  const discover = useMutation({
    mutationFn: () => api(`/companies/${id}/contacts/discover`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["company", id] }),
  });
  const research = useMutation({
    mutationFn: () => api(`/companies/${id}/research`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["company", id] }),
  });
  const lastRun = useMemo(() => q.data?.runs.find((r) => r.agent === "company_research"), [q.data]);
  const lastPeopleRun = useMemo(() => q.data?.runs.find((r) => r.agent === "decision_makers"), [q.data]);
  const primary = q.data?.contacts.find((c) => c.rank === "primary");
  const canOperate = can.operate(session.data?.role);

  return (
    <>
      <Link href="/companies" className="mb-4 inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink"><ArrowLeft className="size-3.5" /> Company Intelligence</Link>
      {q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : q.isPending ? <Skeleton className="h-80 w-full" /> : (
        <>
          <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="mb-1.5 text-[12px] font-medium uppercase tracking-[0.12em] text-amber-600">Evidence dossier</p>
              <h1 className="font-display text-[32px] leading-tight tracking-[-0.02em] text-ink">{q.data.display_name ?? q.data.domain}</h1>
              <div className="mt-2 flex items-center gap-3 text-[13px] text-muted">
                <a href={q.data.website_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 hover:text-ink">{q.data.domain}<ExternalLink className="size-3" /></a>
                <span>·</span><span>Added {formatDate(q.data.created_at)}</span>
              </div>
            </div>
            <div className="flex items-center gap-3">
              <CompanyStatusBadge status={q.data.status} />
              {can.operate(session.data?.role) && (
                <Button onClick={() => research.mutate()} loading={research.isPending} disabled={!!q.data.active_run}>
                  <Microscope className="size-4" />{q.data.icp_assessment ? "Re-research" : "Research company"}
                </Button>
              )}
            </div>
          </div>

          {research.error && (
            <p className="mb-6 flex items-start gap-2 rounded-xl border border-red-100 bg-red-50 px-4 py-3 text-[13px] text-red-700">
              <ShieldAlert className="mt-0.5 size-4 shrink-0" />{research.error.message}
              {research.error.message.includes("Integrations") && <Link href="/integrations" className="ml-1 font-medium underline">Open Integrations</Link>}
            </p>
          )}
          {q.data.active_run ? (
            <div className="mb-6 flex items-center gap-3 rounded-xl border border-blue-50 bg-blue-50/60 px-4 py-3 text-[13px] text-blue-600">
              <Loader2 className="size-4 animate-spin" />
              Research {q.data.active_run.status === "queued" ? "is queued" : "is running"} — reading the website, searching the web and checking every excerpt. This page updates by itself.
              <Link href="/audit" className="ml-auto font-medium underline">Run timeline</Link>
            </div>
          ) : lastRun?.status === "failed" && (
            <p className="mb-6 flex items-start gap-2 rounded-xl border border-red-100 bg-red-50 px-4 py-3 text-[13px] text-red-700">
              <XCircle className="mt-0.5 size-4 shrink-0" />
              <span><span className="font-medium">Last research run failed ({formatDateTime(lastRun.created_at)}):</span> {lastRun.error}</span>
            </p>
          )}

          <div className="grid gap-4 md:grid-cols-3">
            {q.data.icp_assessment ? <IcpScoreCard a={q.data.icp_assessment} /> : (
              <ScorePlaceholder icon={<Target />} title="ICP fit" max={100}>Not assessed. A score appears only after research has collected evidence; unknown criteria are never counted as zero.</ScorePlaceholder>
            )}
            {q.data.intent_assessment ? (
              <Card className="p-5">
                <div className="mb-4 flex items-center gap-2 text-[13px] font-medium text-muted"><Gauge className="size-4" />Buying intent</div>
                <IntentCard a={q.data.intent_assessment} />
              </Card>
            ) : (
              <ScorePlaceholder icon={<Gauge />} title="Buying intent" max={100}>Not assessed. Intent is scored from the same evidence during research; nothing is estimated without it.</ScorePlaceholder>
            )}
            <Card className="p-5">
              <div className="flex items-center gap-2 text-[13px] font-medium text-muted"><Users className="size-4" />Decision-maker</div>
              {primary ? (
                <>
                  <p className="mt-4 font-display text-xl text-ink">{primary.full_name}</p>
                  <p className="mt-1 text-[13px] text-muted">{primary.title}</p>
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    {primary.email && <span className="font-mono text-[12px] text-ink-2">{primary.email}</span>}
                    <EmailBadge c={primary} />
                  </div>
                  {canOperate && (
                    <Button size="sm" className="mt-4" onClick={() => draft.mutate()} loading={draft.isPending}><Pencil className="size-3.5" />Draft email</Button>
                  )}
                  {draft.error && <p className="mt-2 text-[12px] text-red-600">{draft.error.message}{draft.error.message.includes("Settings") && <> <Link href="/settings" className="underline">Open Settings</Link></>}</p>}
                </>
              ) : (
                <>
                  <p className="mt-4 font-display text-xl text-line-strong">{q.data.status === "contact_not_found" ? "None found" : "Not identified"}</p>
                  <p className="mt-3 text-[12px] leading-relaxed text-muted">People are only ever taken from a cited public source or a connected provider — never inferred.</p>
                </>
              )}
            </Card>
          </div>

          <div className="mt-6 grid gap-6 lg:grid-cols-3">
            <div className="space-y-6 lg:col-span-2">
              {q.data.icp_assessment && (
                <Card>
                  <CardHeader title="Decision-makers"
                    description="Found on cited sources and scored in code on problem ownership, authority, seniority, stage fit, current employment and identity."
                    action={canOperate && q.data.status !== "disqualified" ? (
                      <Button size="sm" variant="secondary" onClick={() => discover.mutate()} loading={discover.isPending} disabled={!!q.data.active_people_run}>
                        <Users className="size-3.5" />{q.data.contacts.length ? "Search again" : "Find decision-makers"}
                      </Button>
                    ) : undefined} />
                  {discover.error && <p className="mx-5 mb-3 text-[12px] text-red-600">{discover.error.message}</p>}
                  {q.data.active_people_run ? (
                    <p className="flex items-center gap-2 px-5 pb-5 text-[13px] text-blue-600"><Loader2 className="size-4 animate-spin" />Looking for decision-makers — reading leadership pages and checking every quote.</p>
                  ) : lastPeopleRun?.status === "failed" ? (
                    <p className="px-5 pb-5 text-[13px] text-red-700">Last search failed: {lastPeopleRun.error}</p>
                  ) : null}
                  {q.data.contacts.length > 0 ? (
                    <ul className="divide-y divide-line border-t border-line">
                      {q.data.contacts.map((c) => <ContactRow key={c.id} c={c} canOperate={canOperate} invalidate={() => qc.invalidateQueries({ queryKey: ["company", id] })} />)}
                    </ul>
                  ) : !q.data.active_people_run && (
                    <p className="px-5 pb-5 text-[13px] text-muted">
                      {q.data.status === "contact_not_found" ? "No one with enough evidence was found. Nobody is guessed." : "Not searched yet. Qualified and needs-review companies are searched automatically after research."}
                    </p>
                  )}
                </Card>
              )}
              {q.data.icp_assessment && (
                <>
                  <Card>
                    <CardHeader title="ICP breakdown" description="The model proposes an anchor and cites evidence; the score is computed in code from source reliability and freshness." />
                    <CriteriaTable a={q.data.icp_assessment} selected={filter?.key ?? null}
                      onSelect={(c) => { setFilter(c); if (c) document.getElementById("evidence")?.scrollIntoView({ behavior: "smooth", block: "start" }); }} />
                  </Card>
                  <Card>
                    <CardHeader title="Gates" description="Rejection and review rules that override the score." />
                    <Gates a={q.data.icp_assessment} />
                  </Card>
                </>
              )}
              {q.data.icp_assessment || q.data.evidence.length ? (
                <EvidencePanel evidence={q.data.evidence} filter={filter} onClear={() => setFilter(null)} />
              ) : (
                <Card>
                  <CardHeader title="Evidence" description="Claims with source URL, quoted excerpt, publication and retrieval dates, and reliability." />
                  <div className="flex flex-col items-center px-6 py-12 text-center">
                    <FileSearch className="mb-3 size-6 text-faint" />
                    <p className="text-[14px] font-medium text-ink">No evidence collected</p>
                    <p className="mt-1 max-w-sm text-[13px] text-muted">Run research to read this company&apos;s website and public sources. Nothing appears here until real sources have been retrieved.</p>
                  </div>
                </Card>
              )}
            </div>
            <div className="space-y-6">
              {q.data.documents.length > 0 && <Sources docs={q.data.documents} />}
              <Card>
                <CardHeader title="Campaigns" />
                <ul className="divide-y divide-line">
                  {q.data.campaigns.map((c) => (
                    <li key={c.id} className="flex items-center justify-between px-5 py-2.5 text-[13px]">
                      <Link href={`/campaigns/${c.id}`} className="text-ink hover:text-amber-700">{c.name}</Link>
                      <span className="text-muted">{formatDate(c.added_at)}</span>
                    </li>
                  ))}
                </ul>
              </Card>
              <Card>
                <CardHeader title="Agent runs" description="Every agent execution for this company." />
                {q.data.runs.length === 0 ? <p className="px-5 py-6 text-center text-[13px] text-muted">No agent has run for this company yet.</p> : (
                  <ul className="divide-y divide-line">
                    {q.data.runs.map((r) => (
                      <li key={r.id} className="flex items-center justify-between px-5 py-2.5 text-[13px]">
                        <span>{humanize(r.agent)} <span className="text-muted">· {formatDateTime(r.created_at)}</span></span>
                        <RunStatusBadge status={r.status} />
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
            </div>
          </div>
        </>
      )}
    </>
  );
}
