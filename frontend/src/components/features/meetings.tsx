"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, CalendarPlus, ExternalLink, Video } from "lucide-react";
import type { Tone } from "@/components/ui/badge";
import type { CrmEventStatus, CrmOutbox, MeetingSettings, MeetingStatus, MeetingView, SlotsResponse, ThreadStatus } from "@/lib/types";
import { formatDateTime, humanize } from "@/lib/format";
import { ErrorState, TableSkeleton } from "@/components/ui/states";
import { api } from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Textarea } from "@/components/ui/field";

export const meetingMeta: Record<MeetingStatus, { tone: Tone; label: string }> = {
  booking: { tone: "amber", label: "Booking…" },
  booked: { tone: "green", label: "Booked" },
  declined: { tone: "red", label: "Declined" },
  cancelled: { tone: "neutral", label: "Cancelled" },
  failed: { tone: "red", label: "Failed" },
};

export function MeetingLine({ m, onCancel }: { m: MeetingView; onCancel?: () => void }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
      <div>
        <p className="font-medium text-ink">{m.label}</p>
        <p className="text-muted">{m.attendee_email}{m.attendee_response && m.attendee_response !== "needsAction" ? ` · ${m.attendee_response}` : ""}</p>
        {m.error && <p className="text-red-600">{m.error}</p>}
        {m.cancel_reason && <p className="text-faint">{m.cancel_reason}</p>}
      </div>
      <div className="flex items-center gap-2">
        <Badge tone={meetingMeta[m.status].tone}>{meetingMeta[m.status].label}</Badge>
        {m.meet_link && m.status === "booked" && <a href={m.meet_link} target="_blank" rel="noopener noreferrer" className="text-muted hover:text-ink" aria-label="Meet link"><Video className="size-4" /></a>}
        {m.html_link && <a href={m.html_link} target="_blank" rel="noopener noreferrer" className="text-muted hover:text-ink" aria-label="Calendar event"><ExternalLink className="size-3.5" /></a>}
        {onCancel && m.status === "booked" && <button className="text-muted underline hover:text-ink" onClick={onCancel}>Cancel</button>}
      </div>
    </div>
  );
}

/** Offer times, book an accepted or chosen time, cancel — for one conversation. */
export function SchedulingCard({ threadId, status, operate }: { threadId: string; status: ThreadStatus; operate: boolean }) {
  const qc = useQueryClient();
  const open = ["interested", "needs_attention", "active", "meeting_booked"].includes(status);
  const q = useQuery({ queryKey: ["slots", threadId], queryFn: () => api<SlotsResponse>(`/threads/${threadId}/slots`), enabled: open, retry: false });
  const [custom, setCustom] = useState("");
  const [cancelId, setCancelId] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const refresh = () => { q.refetch(); qc.invalidateQueries({ queryKey: ["thread", threadId] }); qc.invalidateQueries({ queryKey: ["meetings"] }); };
  const propose = useMutation({ mutationFn: () => api<{ draft_id: string }>(`/threads/${threadId}/propose-times`, { method: "POST" }), onSuccess: refresh });
  const book = useMutation({ mutationFn: (start: string) => api(`/threads/${threadId}/meetings`, { method: "POST", json: { start } }), onSuccess: () => { setCustom(""); refresh(); } });
  const cancel = useMutation({
    mutationFn: () => api(`/meetings/${cancelId}/cancel`, { method: "POST", json: { reason } }),
    onSuccess: () => { setCancelId(null); setReason(""); refresh(); },
  });
  if (!open) return null;
  const d = q.data;
  const booked = d?.meetings.find((m) => m.status === "booked");
  const p = d?.proposal;
  const error = (q.error ?? propose.error ?? book.error ?? cancel.error)?.message;
  // the custom time is entered in the meeting time zone; we send it with that zone's offset (IST has no DST)
  const tzOffset = d?.rules.timezone === "Asia/Kolkata" ? "+05:30" : null;

  return (
    <Card className="h-fit">
      <CardHeader title={<span className="flex items-center gap-2"><CalendarClock className="size-4" />Intro call</span>}
        description={d ? `${d.rules.minutes} min · Mon–Fri ${d.rules.day_start}–${d.rules.day_end} ${d.rules.timezone} · ${d.rules.buffer_minutes} min gap between meetings` : undefined} />
      <div className="space-y-4 px-5 pb-5 text-[12.5px]">
        {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-red-700" role="alert">{error}{error.includes("Integrations") && <> <Link href="/integrations" className="underline">Open</Link></>}</p>}
        {booked ? <MeetingLine m={booked} onCancel={operate ? () => setCancelId(booked.id) : undefined} /> : d && (
          <>
            {p && p.status !== "cancelled" && (
              <div className="rounded-lg bg-black/[0.03] p-3">
                <p className="mb-1 font-medium text-ink-2">
                  {p.status === "drafted" ? "Times drafted — waiting for approval" : p.status === "sent" ? "Times offered — waiting for their answer" : p.status === "accepted" ? "They accepted a time" : `Offer ${p.status}`}
                </p>
                <ul className="space-y-1">
                  {p.slots.map((s, i) => (
                    <li key={s.start} className="flex items-center justify-between gap-2">
                      <span className={p.accepted_slot === i + 1 ? "font-medium text-green-700" : "text-ink-2"}>{s.label}</span>
                      {operate && (p.status === "sent" || p.status === "accepted") && (
                        <Button size="sm" variant={p.accepted_slot === i + 1 ? "primary" : "ghost"} onClick={() => book.mutate(s.start)} loading={book.isPending && book.variables === s.start}>Book</Button>
                      )}
                    </li>
                  ))}
                </ul>
                {p.draft_id && p.status === "drafted" && <Link href={`/review/${p.draft_id}`} className="mt-2 inline-block text-amber-700 underline">Review the email</Link>}
              </div>
            )}
            {operate && (!p || p.status === "cancelled" || p.status === "expired") && status !== "meeting_booked" && (
              <div>
                <p className="mb-1 text-muted">Free now on your calendar:</p>
                <ul className="mb-2 space-y-0.5 text-ink-2">{d.slots.map((s) => <li key={s.start}>{s.label}</li>)}</ul>
                <Button size="sm" onClick={() => propose.mutate()} loading={propose.isPending} disabled={!d.slots.length}><CalendarPlus className="size-3.5" />Offer these times</Button>
                <p className="mt-1 text-faint">Creates a reply in Review Studio; nothing is sent until you approve it.</p>
              </div>
            )}
            {operate && tzOffset && (
              <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); book.mutate(`${custom}:00${tzOffset}`); }}>
                <div className="flex-1">
                  <Field label={`Or book a specific time (${d.rules.timezone})`} htmlFor="custom-time">
                    <Input id="custom-time" type="datetime-local" step={1800} value={custom} onChange={(e) => setCustom(e.target.value)} />
                  </Field>
                </div>
                <Button size="sm" type="submit" variant="secondary" disabled={!custom} loading={book.isPending && !!custom}>Book</Button>
              </form>
            )}
          </>
        )}
        {d && d.meetings.filter((m) => m.status !== "booked").length > 0 && (
          <div className="space-y-2 border-t border-line pt-3">{d.meetings.filter((m) => m.status !== "booked").map((m) => <MeetingLine key={m.id} m={m} />)}</div>
        )}
      </div>
      <Dialog open={!!cancelId} onOpenChange={(o) => !o && setCancelId(null)} title="Cancel the call" description="The calendar event is deleted and the attendee is notified by Google.">
        <Textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason (required)" />
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setCancelId(null)}>Keep it</Button>
          <Button variant="danger" onClick={() => cancel.mutate()} loading={cancel.isPending} disabled={reason.trim().length < 3}>Cancel call</Button>
        </div>
      </Dialog>
    </Card>
  );
}

// ---------------------------------------------------------------- meeting rules (Settings)
function MeetingRulesForm({ initial, admin }: { initial: MeetingSettings; admin: boolean }) {
  const qc = useQueryClient();
  const [f, setF] = useState(initial);
  const save = useMutation({
    mutationFn: () => {
      const { meeting_minutes: _ignored, ...body } = f;
      void _ignored;
      return api<MeetingSettings>("/workspace/meetings", { method: "PUT", json: body });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["meeting-settings"] }),
  });
  const num = (k: keyof MeetingSettings) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: Number(e.target.value) });
  const str = (k: keyof MeetingSettings) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  return (
    <form className="grid gap-4 p-5 sm:grid-cols-3" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <Field label="Time zone (IANA)" htmlFor="mr-tz"><Input id="mr-tz" value={f.timezone} onChange={str("timezone")} disabled={!admin} /></Field>
      <Field label="Day starts" htmlFor="mr-start"><Input id="mr-start" type="time" value={f.day_start} onChange={str("day_start")} disabled={!admin} /></Field>
      <Field label="Day ends" htmlFor="mr-end"><Input id="mr-end" type="time" value={f.day_end} onChange={str("day_end")} disabled={!admin} /></Field>
      <Field label="Gap between meetings (min)" htmlFor="mr-buf" hint="At least 5 — meetings are never back to back."><Input id="mr-buf" type="number" min={5} max={120} value={f.buffer_minutes} onChange={num("buffer_minutes")} disabled={!admin} /></Field>
      <Field label="Minimum notice (hours)" htmlFor="mr-notice"><Input id="mr-notice" type="number" min={1} max={168} value={f.min_notice_hours} onChange={num("min_notice_hours")} disabled={!admin} /></Field>
      <Field label="Look ahead (days)" htmlFor="mr-horizon"><Input id="mr-horizon" type="number" min={2} max={30} value={f.horizon_days} onChange={num("horizon_days")} disabled={!admin} /></Field>
      <Field label="Times offered per email" htmlFor="mr-offer"><Input id="mr-offer" type="number" min={1} max={5} value={f.slots_to_offer} onChange={num("slots_to_offer")} disabled={!admin} /></Field>
      <div className="flex flex-wrap items-center gap-3 sm:col-span-3">
        <p className="text-[12.5px] text-muted">Meetings last {f.meeting_minutes} minutes, Monday–Friday (length is set under Outreach).</p>
        {admin && <Button type="submit" size="sm" loading={save.isPending}>Save</Button>}
        {save.isSuccess && <span className="text-[13px] text-green-600">Saved</span>}
        {save.error && <span className="text-[13px] text-red-600" role="alert">{save.error.message}</span>}
      </div>
    </form>
  );
}

export function MeetingRulesCard({ admin }: { admin: boolean }) {
  const q = useQuery({ queryKey: ["meeting-settings"], queryFn: () => api<MeetingSettings>("/workspace/meetings") });
  return (
    <Card>
      <CardHeader title="Meeting rules" description="Used for every time offered or booked. Availability is re-checked against the calendar right before an event is created." />
      {q.error ? <div className="p-5"><ErrorState error={q.error} onRetry={() => q.refetch()} /></div>
        : q.isPending ? <TableSkeleton rows={2} />
        : <MeetingRulesForm key={JSON.stringify(q.data)} initial={q.data} admin={admin} />}
    </Card>
  );
}

// ---------------------------------------------------------------- CRM outbox (Integrations)
const crmTone: Record<CrmEventStatus, Tone> = { pending: "amber", sent: "green", failed: "red", skipped: "neutral" };

export function CrmOutboxCard({ canOperate }: { canOperate: boolean }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["crm-outbox"], queryFn: () => api<CrmOutbox>("/crm/outbox"), refetchInterval: 60_000 });
  const refresh = () => qc.invalidateQueries({ queryKey: ["crm-outbox"] });
  const retry = useMutation({ mutationFn: (id: string) => api(`/crm/events/${id}/retry`, { method: "POST" }), onSuccess: refresh });
  const flush = useMutation({ mutationFn: () => api("/crm/flush", { method: "POST" }), onSuccess: refresh });
  const d = q.data;
  return (
    <Card>
      <CardHeader title="CRM sync"
        description="Every CRM change is written to an outbox in the same transaction as the event, then delivered in order per company with retries."
        action={canOperate && d?.connected ? <Button size="sm" variant="secondary" loading={flush.isPending} onClick={() => flush.mutate()}>Deliver now</Button> : undefined} />
      {q.error ? <div className="p-5"><ErrorState error={q.error} onRetry={() => q.refetch()} /></div> : q.isPending ? <TableSkeleton rows={3} /> : (
        <>
          <div className="flex flex-wrap items-center gap-2 border-b border-line px-5 py-3 text-[12.5px]">
            {d!.connected ? <Badge tone="green">Connected · {humanize(d!.provider ?? "")}</Badge> : <Badge tone="neutral">No CRM connected</Badge>}
            {(["pending", "sent", "failed", "skipped"] as CrmEventStatus[]).map((s) => (
              <span key={s} className="text-muted">{humanize(s)} <span className="tabular text-ink">{d!.counts[s] ?? 0}</span></span>
            ))}
            {flush.error && <span className="text-red-600" role="alert">{flush.error.message}</span>}
          </div>
          {d!.items.length === 0 ? (
            <p className="px-5 py-10 text-center text-[13px] text-muted">
              No CRM events yet. They are created when an email is sent, a reply is classified or a meeting changes.
              {!d!.connected && " Events wait here until a CRM is connected."}
            </p>
          ) : (
            <table className="w-full text-left text-[13px]">
              <thead className="border-b border-line text-[12px] text-muted">
                <tr><th className="px-5 py-2 font-medium">Event</th><th className="px-5 py-2 font-medium">Company</th><th className="px-5 py-2 font-medium">Created</th><th className="px-5 py-2 font-medium">Status</th></tr>
              </thead>
              <tbody className="divide-y divide-line">
                {d!.items.map((e) => (
                  <tr key={e.id}>
                    <td className="px-5 py-2.5 text-ink">{humanize(e.kind)}{e.last_error && <p className="max-w-md text-[12px] text-red-600">{e.last_error}</p>}</td>
                    <td className="px-5 py-2.5 text-ink-2">{e.company}</td>
                    <td className="px-5 py-2.5 text-muted">{formatDateTime(e.created_at)}</td>
                    <td className="px-5 py-2.5">
                      <span className="flex items-center gap-2">
                        <Badge tone={crmTone[e.status]}>{humanize(e.status)}</Badge>
                        {e.attempts > 0 && e.status !== "sent" && <span className="text-[11.5px] text-faint">{e.attempts} tries</span>}
                        {canOperate && e.status === "failed" && <button className="text-[12px] text-muted underline hover:text-ink" onClick={() => retry.mutate(e.id)}>Retry</button>}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </Card>
  );
}
