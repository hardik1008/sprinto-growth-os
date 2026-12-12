"use client";

import Link from "next/link";
import { useState } from "react";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDownLeft, ArrowLeft, ArrowUpRight, Tag, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import type { ReplyLabel, ThreadDetail } from "@/lib/types";
import { cn, formatDateTime } from "@/lib/format";
import { can, useSession } from "@/lib/session";
import { Card, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/field";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { followUpMeta, labelMeta, threadStatusMeta } from "@/components/features/conversations";
import { SchedulingCard } from "@/components/features/meetings";

const LABELS = Object.keys(labelMeta) as ReplyLabel[];

export default function ConversationPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const session = useSession();
  const operate = can.operate(session.data?.role);
  const q = useQuery({ queryKey: ["thread", id], queryFn: () => api<ThreadDetail>(`/threads/${id}`) });
  const [dialog, setDialog] = useState<null | "label" | "close">(null);
  const [label, setLabel] = useState<ReplyLabel>("interested");
  const [note, setNote] = useState("");
  const act = useMutation({
    mutationFn: ({ path, json }: { path: string; json: unknown }) => api<ThreadDetail>(`/threads/${id}/${path}`, { method: "POST", json }),
    onSuccess: (data) => { qc.setQueryData(["thread", id], data); qc.invalidateQueries({ queryKey: ["threads"] }); setDialog(null); setNote(""); },
  });
  const cancel = useMutation({
    mutationFn: (taskId: string) => api(`/follow-ups/${taskId}/cancel`, { method: "POST", json: { reason: "Cancelled from the conversation" } }),
    onSuccess: () => q.refetch(),
  });

  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!q.data) return <Skeleton className="h-96 w-full" />;
  const t = q.data;
  const stopped = t.status === "opted_out" || t.status === "bounced";
  const hasReply = t.messages.some((m) => m.direction === "inbound");

  return (
    <>
      <Link href="/conversations" className="mb-4 inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink"><ArrowLeft className="size-3.5" /> Conversations</Link>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="mb-1.5 text-[12px] font-medium uppercase tracking-[0.12em] text-amber-600">Conversation</p>
          <h1 className="font-display text-[28px] leading-tight text-ink">
            <Link href={`/companies/${t.company.id}`} className="hover:text-amber-700">{t.company.display_name ?? t.company.domain}</Link>
          </h1>
          <p className="mt-1 text-[13px] text-muted">{t.contact ? `${t.contact.full_name}, ${t.contact.title}` : "Contact removed"} · {t.subject}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={threadStatusMeta[t.status].tone} dot>{threadStatusMeta[t.status].label}</Badge>
          {operate && hasReply && !stopped && <Button size="sm" variant="secondary" onClick={() => setDialog("label")}><Tag className="size-3.5" />Correct label</Button>}
          {operate && !stopped && t.status !== "closed" && <Button size="sm" variant="ghost" onClick={() => setDialog("close")}><XCircle className="size-3.5" />Close</Button>}
        </div>
      </div>
      {t.status_reason && <p className="mb-6 rounded-xl bg-black/[0.03] px-4 py-3 text-[13px] text-ink-2">{t.status_reason}</p>}
      {stopped && <p className="mb-6 rounded-xl bg-red-50 px-4 py-3 text-[13px] text-red-700">Outreach to this address has stopped for good and it is on the suppression list.</p>}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          {t.messages.map((m) => (
            <Card key={m.id} className={cn(m.direction === "inbound" && "border-blue-100")}>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-5 py-2.5 text-[12px] text-muted">
                <span className="flex items-center gap-1.5">
                  {m.direction === "inbound" ? <ArrowDownLeft className="size-3.5 text-blue-600" /> : <ArrowUpRight className="size-3.5 text-amber-600" />}
                  <span className="font-mono text-ink-2">{m.from_email}</span>
                  {m.manual && <Badge>written in Gmail</Badge>}
                  {m.status === "failed" && <Badge tone="red">not sent</Badge>}
                  {m.status === "sending" && <Badge tone="amber">outcome unknown</Badge>}
                </span>
                <span>{formatDateTime(m.occurred_at)}</span>
              </div>
              <pre className="whitespace-pre-wrap px-5 py-4 font-sans text-[13.5px] leading-relaxed text-ink-2">{m.body_text}</pre>
              {m.classifications.map((c) => (
                <div key={c.id} className="border-t border-line bg-canvas/50 px-5 py-3 text-[12.5px]">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={labelMeta[c.label].tone}>{labelMeta[c.label].label}</Badge>
                    <span className="text-faint">{c.classifier === "llm" ? `model · ${Math.round(c.confidence * 100)}% confident` : c.classifier === "rule" ? "rule" : "set by a person"}</span>
                    {c.needs_review && <Badge tone="amber">needs a person</Badge>}
                  </div>
                  <p className="mt-1 text-ink-2">{c.rationale}</p>
                  {c.evidence.map((e) => <blockquote key={e} className="mt-1 border-l-2 border-blue-200 pl-2 text-muted">“{e}”</blockquote>)}
                  {c.details.proposed_times?.length ? <p className="mt-1 text-muted">Proposed times: {c.details.proposed_times.join("; ")}</p> : null}
                  {c.details.referral_name && <p className="mt-1 text-muted">Referred to {c.details.referral_name}{c.details.referral_email ? ` <${c.details.referral_email}>` : ""}</p>}
                  {c.details.return_date && <p className="mt-1 text-muted">Back on {c.details.return_date}</p>}
                  <p className="mt-1 text-faint">Action taken: {c.action}</p>
                </div>
              ))}
            </Card>
          ))}
        </div>
        <div className="space-y-6">
        <SchedulingCard threadId={t.id} status={t.status} operate={operate} />
        <Card className="h-fit">
          <CardHeader title="Follow-ups" description="Drafted for your approval when due; cancelled as soon as they reply, opt out or bounce." />
          {t.follow_ups.length === 0 ? <p className="px-5 pb-5 text-[13px] text-muted">None scheduled.</p> : (
            <ul className="divide-y divide-line">
              {t.follow_ups.map((f) => (
                <li key={f.id} className="px-5 py-3 text-[12.5px]">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-ink-2">#{f.step} · {formatDateTime(f.due_at)}</span>
                    <Badge tone={followUpMeta[f.status].tone}>{followUpMeta[f.status].label}</Badge>
                  </div>
                  {f.cancel_reason && <p className="mt-1 text-faint">{f.cancel_reason}</p>}
                  {f.error && <p className="mt-1 text-red-600">{f.error}</p>}
                  <div className="mt-1.5 flex gap-3">
                    {f.draft_id && <Link href={`/review/${f.draft_id}`} className="text-amber-700 underline">Open draft</Link>}
                    {operate && (f.status === "scheduled" || f.status === "drafted") && (
                      <button className="text-muted underline hover:text-ink" onClick={() => cancel.mutate(f.id)}>Cancel</button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
        </div>
      </div>

      {act.error && <p className="mt-4 rounded-xl bg-red-50 px-4 py-3 text-[13px] text-red-700" role="alert">{act.error.message}</p>}
      <Dialog open={dialog === "label"} onOpenChange={(o) => !o && setDialog(null)} title="Correct the label"
        description="The label's fixed actions run again (for example, an opt-out suppresses the address; interested stops follow-ups). Recorded in the audit log.">
        <div className="grid grid-cols-2 gap-2">
          {LABELS.map((l) => (
            <label key={l} className={cn("flex items-center gap-2 rounded-lg border px-3 py-2 text-[13px]", label === l ? "border-ink" : "border-line")}>
              <input type="radio" name="label" checked={label === l} onChange={() => setLabel(l)} />{labelMeta[l].label}
            </label>
          ))}
        </div>
        <Textarea className="mt-3" rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why (required)" />
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setDialog(null)}>Cancel</Button>
          <Button onClick={() => act.mutate({ path: "label", json: { label, note } })} loading={act.isPending} disabled={note.trim().length < 3}>Apply</Button>
        </div>
      </Dialog>
      <Dialog open={dialog === "close"} onOpenChange={(o) => !o && setDialog(null)} title="Close conversation" description="Stops any pending follow-ups.">
        <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Reason (required)" />
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setDialog(null)}>Cancel</Button>
          <Button variant="danger" onClick={() => act.mutate({ path: "close", json: { reason: note } })} loading={act.isPending} disabled={note.trim().length < 3}>Close</Button>
        </div>
      </Dialog>
    </>
  );
}
