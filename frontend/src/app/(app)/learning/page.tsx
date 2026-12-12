"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, FlaskConical } from "lucide-react";
import { api } from "@/lib/api";
import type { LearningOverview, LearningRule, LearningRuleStatus } from "@/lib/types";
import { cn, formatDate, formatDateTime, humanize } from "@/lib/format";
import { can, useSession } from "@/lib/session";
import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader } from "@/components/ui/card";
import { Badge, type Tone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Textarea } from "@/components/ui/field";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/states";

const statusMeta: Record<LearningRuleStatus, { tone: Tone; label: string }> = {
  proposed: { tone: "amber", label: "Proposed" },
  active: { tone: "green", label: "Active" },
  retired: { tone: "neutral", label: "Retired" },
  rejected: { tone: "red", label: "Rejected" },
};
const categoryLabel: Record<string, string> = {
  length: "Length", subject: "Subject line", opening: "Opening", cta: "Closing ask", phrase: "Phrase",
};

type Action = { kind: "activate" | "revise" | "retire" | "reject"; rule: LearningRule };

function Evidence({ r }: { r: LearningRule }) {
  const [open, setOpen] = useState(false);
  const ex = r.evidence.examples ?? [];
  if (!ex.length) return null;
  return (
    <div className="mt-2">
      <button onClick={() => setOpen(!open)} className="inline-flex items-center gap-1 text-[12px] font-medium text-amber-700 hover:text-amber-800">
        <ChevronDown className={cn("size-3 transition-transform", open && "rotate-180")} />
        From {r.evidence.count} approved drafts at {r.evidence.companies} companies
      </button>
      {open && (
        <ul className="mt-2 space-y-2 rounded-lg bg-black/[0.02] p-3 text-[12px]">
          {ex.map((e) => {
            const d = e.detail as { from?: unknown; to?: unknown; sentences?: string[] };
            return (
              <li key={e.example_id}>
                <Link href={`/review/${e.draft_id}`} className="font-medium text-ink-2 hover:text-amber-700">{e.company}</Link>
                {typeof d.from === "string" && <p className="text-muted"><span className="text-faint">Agent:</span> {d.from}</p>}
                {typeof d.to === "string" && <p className="text-ink-2"><span className="text-faint">Approved:</span> {d.to}</p>}
                {typeof d.from === "number" && <p className="text-muted">{d.from} → {String(d.to)} words</p>}
                {d.sentences?.map((s) => <p key={s} className="text-muted line-through decoration-red-300">{s}</p>)}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function RuleCard({ r, versions, operate, onAction }: {
  r: LearningRule; versions: LearningRule[]; operate: boolean; onAction: (a: Action) => void;
}) {
  return (
    <li className="px-5 py-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2 text-[12px]">
            <Badge tone={statusMeta[r.status].tone}>{statusMeta[r.status].label}</Badge>
            <span className="font-medium text-ink-2">{categoryLabel[r.category] ?? humanize(r.category)}</span>
            <span className="text-faint">v{r.version}</span>
            {r.edited && <span className="text-faint">· reworded by a person</span>}
            {r.used_in_versions > 0 && <span className="text-faint">· used in {r.used_in_versions} draft version{r.used_in_versions === 1 ? "" : "s"}</span>}
          </div>
          <p className="mt-1.5 text-[14px] leading-relaxed text-ink">{r.text}</p>
          {r.decided_by && (
            <p className="mt-1 text-[12px] text-muted">
              {r.status === "active" ? "Activated" : humanize(r.status)} by {r.decided_by} {r.decided_at ? formatDateTime(r.decided_at) : ""}
              {r.decision_reason ? ` — ${r.decision_reason}` : ""}
            </p>
          )}
          <Evidence r={r} />
          {versions.length > 0 && (
            <details className="mt-2 text-[12px]">
              <summary className="cursor-pointer text-muted hover:text-ink">Other versions ({versions.length})</summary>
              <ul className="mt-2 space-y-2">
                {versions.map((v) => (
                  <li key={v.id} className="flex flex-wrap items-start justify-between gap-2 rounded-lg bg-black/[0.02] p-2">
                    <span className="min-w-0 flex-1"><Badge tone={statusMeta[v.status].tone}>v{v.version} {statusMeta[v.status].label}</Badge> <span className="text-ink-2">{v.text}</span></span>
                    {operate && v.status === "retired" && <Button size="sm" variant="ghost" onClick={() => onAction({ kind: "activate", rule: v })}>Restore this version</Button>}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
        {operate && (
          <div className="flex shrink-0 gap-2">
            {r.status === "proposed" && <>
              <Button size="sm" onClick={() => onAction({ kind: "activate", rule: r })}>Review & activate</Button>
              <Button size="sm" variant="ghost" onClick={() => onAction({ kind: "reject", rule: r })}>Reject</Button>
            </>}
            {r.status === "active" && <>
              <Button size="sm" variant="secondary" onClick={() => onAction({ kind: "revise", rule: r })}>Revise</Button>
              <Button size="sm" variant="ghost" onClick={() => onAction({ kind: "retire", rule: r })}>Retire</Button>
            </>}
            {r.status === "retired" && <Button size="sm" variant="secondary" onClick={() => onAction({ kind: "activate", rule: r })}>Re-activate</Button>}
          </div>
        )}
      </div>
    </li>
  );
}

function ActionDialog({ action, onClose }: { action: Action | null; onClose: () => void }) {
  const qc = useQueryClient();
  const r = action?.rule;
  const [text, setText] = useState(r?.text ?? "");
  const [reason, setReason] = useState("");
  const m = useMutation({
    mutationFn: () => {
      if (!action || !r) throw new Error("No rule");
      const json = action.kind === "activate" ? (r.status === "proposed" ? { text } : {})
        : action.kind === "revise" ? { text } : { reason };
      return api(`/learning/rules/${r.id}/${action.kind}`, { method: "POST", json });
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["learning"] }); onClose(); },
  });
  if (!action || !r) return null;
  const editing = action.kind === "revise" || (action.kind === "activate" && r.status === "proposed");
  const titles = { activate: r.status === "proposed" ? "Activate rule" : `Restore version ${r.version}`, revise: "Revise rule",
    retire: "Retire rule", reject: "Reject proposed rule" };
  const descriptions = {
    activate: r.status === "proposed"
      ? "Active rules are added to every new draft and follow-up prompt. Reword it if you like; the engine's wording is kept for the record."
      : "This version becomes active again and the current version is retired.",
    revise: "Creates a new active version. The current version is retired and can be restored.",
    retire: "The rule stops being used in new drafts. It can be re-activated later.",
    reject: "The rule is not used. It is only proposed again if three new drafts from three other companies show the same edit.",
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={titles[action.kind]} description={descriptions[action.kind]}>
      <div className="space-y-3">
        {editing ? (
          <Field label="Rule given to the drafting model" htmlFor="rule-text" hint={`${text.trim().length} / 600 characters`}>
            <Textarea id="rule-text" rows={5} value={text} onChange={(e) => setText(e.target.value)} />
          </Field>
        ) : action.kind === "activate" ? <p className="text-[13px] text-ink-2">{r.text}</p> : (
          <Field label="Reason (kept in the audit trail)" htmlFor="rule-reason">
            <Textarea id="rule-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
        )}
        {m.error && <p className="text-[12px] text-red-600" role="alert">{m.error.message}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button loading={m.isPending} onClick={() => m.mutate()}
            variant={action.kind === "reject" || action.kind === "retire" ? "danger" : "primary"}
            disabled={editing ? text.trim().length < 10 || text.trim().length > 600 : action.kind !== "activate" && reason.trim().length < 3}>
            {action.kind === "activate" ? "Activate" : humanize(action.kind)}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

export default function LearningPage() {
  const session = useSession();
  const operate = can.operate(session.data?.role);
  const q = useQuery({ queryKey: ["learning"], queryFn: () => api<LearningOverview>("/learning") });
  const [action, setAction] = useState<Action | null>(null);
  const d = q.data;
  // One card per rule: the active or newest version, with the others listed under it.
  const groups = new Map<string, LearningRule[]>();
  for (const r of d?.rules ?? []) groups.set(r.rule_key, [...(groups.get(r.rule_key) ?? []), r]);
  const cards = [...groups.values()].map((vs) => {
    const main = vs.find((v) => v.status === "active") ?? vs.find((v) => v.status === "proposed") ?? vs[0];
    return { main, others: vs.filter((v) => v.id !== main.id) };
  });
  const order: LearningRuleStatus[] = ["proposed", "active", "retired", "rejected"];
  cards.sort((a, b) => order.indexOf(a.main.status) - order.indexOf(b.main.status));

  return (
    <>
      <PageHeader eyebrow="Agent 16" title="Learning Lab"
        description="Patterns in how you edit drafts, turned into writing rules. Nothing is used until you activate it; every rule is versioned and can be rolled back. No model is fine-tuned." />
      {q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : q.isPending ? <Card><TableSkeleton /></Card> : (
        <div className="space-y-6">
          <div className="grid gap-4 sm:grid-cols-4">
            {[
              ["Approved drafts", d!.stats.approved_drafts],
              ["Edited before approval", d!.stats.edited_examples],
              ["Rules waiting for you", d!.stats.proposed_rules],
              [`Active rules (max ${d!.max_active})`, d!.stats.active_rules],
            ].map(([label, value]) => (
              <Card key={label as string} className="px-5 py-4">
                <p className="text-[12px] text-muted">{label}</p>
                <p className="tabular mt-1 text-2xl font-semibold text-ink">{value}</p>
              </Card>
            ))}
          </div>

          <Card>
            <CardHeader title="Writing rules"
              description={`A rule is proposed when the same kind of edit appears in at least ${d!.min_support} approved drafts for ${d!.min_support} different companies.`} />
            {cards.length === 0 ? (
              <EmptyState icon={<FlaskConical />} title={d!.stats.edited_examples ? "No pattern yet" : "No edits to learn from yet"}>
                {d!.stats.edited_examples
                  ? `${d!.stats.edited_examples} edited draft${d!.stats.edited_examples === 1 ? "" : "s"} so far. A rule appears once the same change shows up for ${d!.min_support} different companies.`
                  : "When you edit a draft in the Review Studio and then approve it, the change is compared with the agent's version here."}
              </EmptyState>
            ) : (
              <ul className="divide-y divide-line">
                {cards.map(({ main, others }) => <RuleCard key={main.rule_key} r={main} versions={others} operate={operate} onAction={setAction} />)}
              </ul>
            )}
          </Card>

          {d!.examples.length > 0 && (
            <Card>
              <CardHeader title="Recent edits" description="What changed between the agent's draft and the version you approved." />
              <ul className="divide-y divide-line">
                {d!.examples.map((e) => (
                  <li key={e.id} className="flex flex-wrap items-center justify-between gap-2 px-5 py-2.5 text-[12.5px]">
                    <span>
                      <Link href={`/review/${e.draft_id}`} className="font-medium text-ink hover:text-amber-700">{e.company}</Link>
                      <span className="text-faint"> · {humanize(e.kind)} · {formatDate(e.created_at)}</span>
                    </span>
                    <span className="flex flex-wrap items-center gap-1.5">
                      {e.signals.length === 0 ? <span className="text-faint">Small edits only</span>
                        : e.signals.map((s) => <Badge key={s.key}>{s.category === "phrase" ? "Removed phrases" : categoryLabel[s.category] ?? s.key}{s.key === "length:shorter" ? " ↓" : s.key === "length:longer" ? " ↑" : ""}</Badge>)}
                      {e.stats.words_from !== undefined && <span className="tabular text-faint">{e.stats.words_from} → {e.stats.words_to} words</span>}
                    </span>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
      )}
      <ActionDialog key={action ? action.rule.id + action.kind : "none"} action={action} onClose={() => setAction(null)} />
    </>
  );
}
