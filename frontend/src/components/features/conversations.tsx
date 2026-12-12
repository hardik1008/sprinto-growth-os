"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Mail, RefreshCw } from "lucide-react";
import Link from "next/link";
import type { Tone } from "@/components/ui/badge";
import type { FollowUpStatus, Mailbox, ReplyLabel, ThreadStatus } from "@/lib/types";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { Button } from "@/components/ui/button";

export const threadStatusMeta: Record<ThreadStatus, { tone: Tone; label: string }> = {
  active: { tone: "blue", label: "Awaiting reply" },
  needs_attention: { tone: "amber", label: "Needs you" },
  interested: { tone: "green", label: "Interested" },
  meeting_booked: { tone: "green", label: "Meeting booked" },
  not_interested: { tone: "neutral", label: "Not interested" },
  opted_out: { tone: "red", label: "Opted out" },
  bounced: { tone: "red", label: "Bounced" },
  closed: { tone: "neutral", label: "Closed" },
};

export const labelMeta: Record<ReplyLabel, { tone: Tone; label: string }> = {
  interested: { tone: "green", label: "Interested" },
  meeting_request: { tone: "green", label: "Meeting request" },
  question: { tone: "amber", label: "Question" },
  not_now: { tone: "amber", label: "Not now" },
  not_interested: { tone: "neutral", label: "Not interested" },
  opt_out: { tone: "red", label: "Opt-out" },
  referral: { tone: "amber", label: "Referral" },
  out_of_office: { tone: "neutral", label: "Out of office" },
  auto_reply: { tone: "neutral", label: "Auto-reply" },
  bounce: { tone: "red", label: "Bounce" },
  unclear: { tone: "amber", label: "Unclear" },
};

export const followUpMeta: Record<FollowUpStatus, { tone: Tone; label: string }> = {
  scheduled: { tone: "blue", label: "Scheduled" },
  drafted: { tone: "amber", label: "Awaiting approval" },
  sent: { tone: "green", label: "Sent" },
  cancelled: { tone: "neutral", label: "Cancelled" },
};

/** Mailbox connection, today's sends against the limit, last sync and a Sync-now button. */
export function MailboxBar({ canSync }: { canSync: boolean }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["mailbox"], queryFn: () => api<Mailbox>("/mailbox"), refetchInterval: 30_000 });
  const sync = useMutation({
    mutationFn: () => api("/mailbox/sync", { method: "POST" }),
    onSuccess: () => setTimeout(() => { qc.invalidateQueries({ queryKey: ["mailbox"] }); qc.invalidateQueries({ queryKey: ["threads"] }); }, 4000),
  });
  const m = q.data;
  if (!m) return null;
  return (
    <div className="mb-5 flex flex-wrap items-center gap-x-5 gap-y-2 rounded-xl border border-line bg-white px-4 py-3 text-[12.5px] text-muted">
      <span className="flex items-center gap-1.5"><Mail className="size-3.5" />
        {m.connected ? <span className="font-mono text-ink-2">{m.account}</span> : <>No mailbox connected — <Link href="/integrations" className="underline">connect Google</Link></>}
      </span>
      <span>Sent today <span className="tabular font-medium text-ink">{m.sent_today}</span> / {m.daily_limit}</span>
      <span>{m.last_sync ? `Last sync ${formatDateTime(m.last_sync.at)}` : "Not synced yet"}</span>
      {m.last_sync?.errors?.length ? <span className="text-red-600">{m.last_sync.errors[0]}</span> : null}
      {m.unknown_outcomes > 0 && <span className="text-amber-700">{m.unknown_outcomes} send(s) with unknown outcome — being checked</span>}
      {canSync && m.connected && (
        <Button size="sm" variant="secondary" className="ml-auto" onClick={() => sync.mutate()} loading={sync.isPending}>
          <RefreshCw className="size-3.5" />Sync now
        </Button>
      )}
      {sync.error && <span className="w-full text-red-600">{sync.error.message}</span>}
    </div>
  );
}
