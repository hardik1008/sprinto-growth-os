"use client";

import { useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import * as Tabs from "@radix-ui/react-tabs";
import { History, Workflow } from "lucide-react";
import { api, qs } from "@/lib/api";
import type { AuditEntry, RunDetail, RunSummary } from "@/lib/types";
import { cn, formatDateTime, humanize } from "@/lib/format";
import { PageHeader } from "@/components/ui/page-header";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/ui/dialog";
import { EmptyState, ErrorState, Skeleton, TableSkeleton } from "@/components/ui/states";
import { RunStatusBadge } from "@/components/ui/status";
import { ActorIcon, describeAudit } from "@/components/features/activity-feed";

const FILTERS = [
  { value: "", label: "All" },
  { value: "campaign.", label: "Campaigns" },
  { value: "integration.", label: "Integrations" },
  { value: "member.", label: "Members" },
  { value: "suppression.", label: "Suppression" },
  { value: "auth.", label: "Sign-ins" },
];

function AuditLog() {
  const [action, setAction] = useState("");
  const [selected, setSelected] = useState<AuditEntry | null>(null);
  const q = useInfiniteQuery({
    queryKey: ["audit", action],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) => api<{ items: AuditEntry[]; next_before: string | null }>(`/audit${qs({ action, before: pageParam, limit: 50 })}`),
    getNextPageParam: (last) => last.next_before ?? undefined,
  });
  const items = q.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <Card>
      <div className="flex flex-wrap gap-1 border-b border-line px-4 py-2.5">
        {FILTERS.map((f) => (
          <button key={f.value} onClick={() => setAction(f.value)}
            className={cn("rounded-md px-2.5 py-1 text-[12.5px]", action === f.value ? "bg-ink text-white" : "text-muted hover:bg-black/[0.04] hover:text-ink")}>{f.label}</button>
        ))}
      </div>
      {q.error ? <div className="p-5"><ErrorState error={q.error} onRetry={() => q.refetch()} /></div> : q.isPending ? <TableSkeleton /> : items.length === 0 ? (
        <EmptyState icon={<History />} title="No audit entries">Nothing has been recorded for this filter.</EmptyState>
      ) : (
        <>
          <ul className="divide-y divide-line">
            {items.map((e) => (
              <li key={e.id}>
                <button onClick={() => setSelected(e)} className="flex w-full items-start gap-3 px-5 py-3 text-left hover:bg-canvas/60">
                  <ActorIcon type={e.actor_type} />
                  <div className="min-w-0 flex-1">
                    <p className="text-[13px] text-ink-2"><span className="font-medium text-ink">{e.actor?.full_name ?? humanize(e.actor_type)}</span> {describeAudit(e)}</p>
                    <p className="mt-0.5 font-mono text-[11px] text-faint">{e.action}</p>
                  </div>
                  <time className="shrink-0 text-[12px] text-muted" dateTime={e.created_at}>{formatDateTime(e.created_at)}</time>
                </button>
              </li>
            ))}
          </ul>
          {q.hasNextPage && <div className="border-t border-line p-3 text-center"><Button size="sm" variant="secondary" onClick={() => q.fetchNextPage()} loading={q.isFetchingNextPage}>Load older entries</Button></div>}
        </>
      )}
      <Sheet open={!!selected} onOpenChange={(o) => !o && setSelected(null)} title={selected ? humanize(selected.action) : ""} description={selected ? formatDateTime(selected.created_at) : undefined}>
        {selected && (
          <dl className="space-y-4 text-[13px]">
            <div><dt className="text-muted">Actor</dt><dd className="mt-0.5 text-ink">{selected.actor ? `${selected.actor.full_name} (${selected.actor.email})` : humanize(selected.actor_type)}</dd></div>
            <div><dt className="text-muted">Entity</dt><dd className="mt-0.5 font-mono text-[12px] text-ink">{selected.entity_type ?? "—"} {selected.entity_id ?? ""}</dd></div>
            <div><dt className="text-muted">IP address</dt><dd className="mt-0.5 text-ink">{selected.ip ?? "—"}</dd></div>
            {selected.before && <div><dt className="text-muted">Before</dt><dd><pre className="mt-1 overflow-auto rounded-lg bg-canvas p-3 text-[12px]">{JSON.stringify(selected.before, null, 2)}</pre></dd></div>}
            {selected.after && <div><dt className="text-muted">After</dt><dd><pre className="mt-1 overflow-auto rounded-lg bg-canvas p-3 text-[12px]">{JSON.stringify(selected.after, null, 2)}</pre></dd></div>}
          </dl>
        )}
      </Sheet>
    </Card>
  );
}

function RunTimeline({ id }: { id: string }) {
  const q = useQuery({ queryKey: ["run", id], queryFn: () => api<RunDetail>(`/runs/${id}`) });
  if (q.error) return <ErrorState error={q.error} />;
  if (q.isPending) return <Skeleton className="h-48 w-full" />;
  const r = q.data;
  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3 text-[13px]"><RunStatusBadge status={r.status} /><span className="text-muted">{formatDateTime(r.started_at)} → {formatDateTime(r.finished_at)}</span></div>
      <ol className="relative space-y-5 border-l border-line pl-5">
        {r.events.map((e) => (
          <li key={e.seq} className="relative">
            <span className={cn("absolute -left-[25px] top-1 size-2.5 rounded-full ring-4 ring-surface", e.type === "error" ? "bg-red-600" : e.type === "completed" ? "bg-green-500" : "bg-amber-500")} />
            <p className="text-[12px] text-muted">{humanize(e.type)} · {formatDateTime(e.created_at)}</p>
            <p className="mt-0.5 text-[13.5px] text-ink">{e.message}</p>
            {Object.keys(e.payload).length > 0 && <pre className="mt-2 overflow-auto rounded-lg bg-canvas p-3 text-[11.5px] text-ink-2">{JSON.stringify(e.payload, null, 2)}</pre>}
          </li>
        ))}
      </ol>
      {r.error && <ErrorState error={new Error(r.error)} />}
    </div>
  );
}

function Runs() {
  const [selected, setSelected] = useState<RunSummary | null>(null);
  const q = useQuery({ queryKey: ["runs"], queryFn: () => api<RunSummary[]>("/runs") });
  return (
    <Card>
      {q.error ? <div className="p-5"><ErrorState error={q.error} /></div> : q.isPending ? <TableSkeleton /> : q.data.length === 0 ? (
        <EmptyState icon={<Workflow />} title="No agent runs yet">Each agent execution — starting with campaign intake — is recorded here with a step-by-step timeline.</EmptyState>
      ) : (
        <table className="w-full text-left text-[13.5px]">
          <thead className="border-b border-line text-[12px] text-muted"><tr><th className="px-5 py-2.5 font-medium">Agent</th><th className="px-5 py-2.5 font-medium">Subject</th><th className="px-5 py-2.5 font-medium">Status</th><th className="px-5 py-2.5 font-medium">Started</th></tr></thead>
          <tbody className="divide-y divide-line">
            {q.data.map((r) => (
              <tr key={r.id} className="cursor-pointer hover:bg-canvas/60" onClick={() => setSelected(r)}>
                <td className="px-5 py-3 font-medium text-ink">{humanize(r.agent)}</td>
                <td className="px-5 py-3 text-muted">{r.subject_type ? humanize(r.subject_type) : "—"}</td>
                <td className="px-5 py-3"><RunStatusBadge status={r.status} /></td>
                <td className="px-5 py-3 text-muted">{formatDateTime(r.started_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <Sheet open={!!selected} onOpenChange={(o) => !o && setSelected(null)} title={selected ? humanize(selected.agent) : ""} description="Run timeline">
        {selected && <RunTimeline id={selected.id} />}
      </Sheet>
    </Card>
  );
}

export default function AuditPage() {
  return (
    <>
      <PageHeader eyebrow="Governance" title="Audit Trail" description="An append-only record of every action by people and agents, and an inspectable timeline for every agent run." />
      <Tabs.Root defaultValue="audit">
        <Tabs.List className="mb-4 inline-flex rounded-lg border border-line bg-surface p-0.5 shadow-card">
          {[["audit", "Audit log"], ["runs", "Agent runs"]].map(([v, l]) => (
            <Tabs.Trigger key={v} value={v} className="rounded-md px-3 py-1.5 text-[13px] text-muted data-[state=active]:bg-ink data-[state=active]:text-white">{l}</Tabs.Trigger>
          ))}
        </Tabs.List>
        <Tabs.Content value="audit"><AuditLog /></Tabs.Content>
        <Tabs.Content value="runs"><Runs /></Tabs.Content>
      </Tabs.Root>
    </>
  );
}
