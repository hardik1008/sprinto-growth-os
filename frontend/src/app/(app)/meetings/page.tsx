"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock } from "lucide-react";
import { api } from "@/lib/api";
import type { MeetingView, OfferedSlot, ProposalStatus } from "@/lib/types";
import { cn, formatDateTime, humanize } from "@/lib/format";
import { can, useSession } from "@/lib/session";
import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Textarea } from "@/components/ui/field";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/ui/states";
import { MeetingLine } from "@/components/features/meetings";

interface ProposalRow {
  id: string; status: ProposalStatus; slots: OfferedSlot[]; accepted_slot: number | null; expires_at: string;
  thread_id: string; draft_id: string | null; company: { id: string; domain: string; display_name: string | null };
}
interface MeetingsResponse { items: MeetingView[]; proposals: ProposalRow[]; calendar_connected: boolean }

type Scope = "upcoming" | "past" | "all";

export default function MeetingsPage() {
  const session = useSession();
  const operate = can.operate(session.data?.role);
  const qc = useQueryClient();
  const [scope, setScope] = useState<Scope>("upcoming");
  const [cancelling, setCancelling] = useState<MeetingView | null>(null);
  const [reason, setReason] = useState("");
  const q = useQuery({ queryKey: ["meetings", scope], queryFn: () => api<MeetingsResponse>(`/meetings?scope=${scope}`), refetchInterval: 60_000 });
  const cancel = useMutation({
    mutationFn: (id: string) => api(`/meetings/${id}/cancel`, { method: "POST", json: { reason } }),
    onSuccess: () => { setCancelling(null); setReason(""); qc.invalidateQueries({ queryKey: ["meetings"] }); },
  });
  const d = q.data;
  return (
    <>
      <PageHeader eyebrow="Agent 14" title="Meetings"
        description="30-minute introductory calls booked on the connected Google Calendar. Every time is checked against the meeting rules and real availability right before the event is created." />
      {q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : (
        <div className="space-y-6">
          {d && !d.calendar_connected && (
            <div className="rounded-xl border border-line bg-surface px-5 py-4 text-[13.5px] text-ink-2">
              <p className="font-medium text-ink">Google Calendar is not connected</p>
              <p className="mt-1 text-muted">Times can only be offered or booked from real availability. Connect the Google account on the <Link href="/integrations" className="underline">Integrations</Link> page.</p>
            </div>
          )}

          {d && d.proposals.length > 0 && (
            <Card>
              <CardHeader title="Times offered" description="Waiting for the prospect to pick one, or for you to book it." />
              <ul className="divide-y divide-line">
                {d.proposals.map((p) => (
                  <li key={p.id} className="flex flex-wrap items-start justify-between gap-3 px-5 py-3 text-[13px]">
                    <div>
                      <Link href={`/conversations/${p.thread_id}`} className="font-medium text-ink hover:text-amber-700">{p.company.display_name ?? p.company.domain}</Link>
                      <ul className="mt-1 space-y-0.5 text-muted">
                        {p.slots.map((s, i) => <li key={s.start} className={cn(p.accepted_slot === i && "font-medium text-green-700")}>{s.label}{p.accepted_slot === i && " — accepted"}</li>)}
                      </ul>
                    </div>
                    <div className="text-right">
                      <Badge tone={p.status === "accepted" ? "green" : p.status === "sent" ? "blue" : "amber"}>{p.status === "drafted" ? "Email awaiting approval" : humanize(p.status)}</Badge>
                      <p className="mt-1 text-[11.5px] text-faint">Expires {formatDateTime(p.expires_at)}</p>
                    </div>
                  </li>
                ))}
              </ul>
            </Card>
          )}

          <Card>
            <div className="flex flex-wrap gap-2 border-b border-line px-5 py-3">
              {(["upcoming", "past", "all"] as Scope[]).map((s) => (
                <button key={s} onClick={() => setScope(s)}
                  className={cn("rounded-full px-3 py-1 text-[12.5px] font-medium", scope === s ? "bg-ink text-white" : "text-muted hover:bg-black/[0.04]")}>{humanize(s)}</button>
              ))}
            </div>
            {q.isPending ? <TableSkeleton /> : d!.items.length === 0 ? (
              <EmptyState icon={<CalendarClock />} title={scope === "past" ? "No past meetings" : "No meetings booked"}>
                Meetings are booked from a conversation once a prospect is interested: offer times from your calendar,
                or book the time they accepted. Rules: Monday–Friday, within working hours, never back to back.
              </EmptyState>
            ) : (
              <ul className="divide-y divide-line">
                {d!.items.map((m) => (
                  <li key={m.id} className="px-5 py-3">
                    <div className="mb-1 text-[12px] text-muted">
                      <Link href={m.thread_id ? `/conversations/${m.thread_id}` : `/companies/${m.company.id}`} className="font-medium text-ink-2 hover:text-amber-700">{m.company.display_name ?? m.company.domain}</Link>
                      {m.contact && <> · {m.contact.full_name}, {m.contact.title}</>}
                    </div>
                    <MeetingLine m={m} onCancel={operate ? () => setCancelling(m) : undefined} />
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}

      <Dialog open={!!cancelling} onOpenChange={(o) => !o && setCancelling(null)} title="Cancel meeting"
        description="The calendar event is deleted and the attendee is notified by Google Calendar.">
        <div className="space-y-4">
          <p className="text-[13px] text-ink-2">{cancelling?.label}</p>
          <Field label="Reason (kept in the audit log)" htmlFor="cancel-reason"><Textarea id="cancel-reason" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
          {cancel.error && <p className="text-[13px] text-red-600" role="alert">{cancel.error.message}</p>}
          <div className="flex justify-end gap-2">
            <Button variant="secondary" size="sm" onClick={() => setCancelling(null)}>Keep</Button>
            <Button size="sm" loading={cancel.isPending} disabled={!reason.trim()} onClick={() => cancelling && cancel.mutate(cancelling.id)}>Cancel meeting</Button>
          </div>
        </div>
      </Dialog>
    </>
  );
}
