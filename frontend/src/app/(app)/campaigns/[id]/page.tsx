"use client";

import Link from "next/link";
import { useState } from "react";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ExternalLink, Loader2, Microscope } from "lucide-react";
import { api } from "@/lib/api";
import type { CampaignDetail } from "@/lib/types";
import { formatDateTime, humanize, plural } from "@/lib/format";
import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { CompanyStatusBadge } from "@/components/ui/status";
import { IntakeReportView } from "@/components/features/intake-report";
import { IcpCell } from "@/components/features/icp";
import { Button } from "@/components/ui/button";
import { can, useSession } from "@/lib/session";

const IN_FLIGHT = new Set(["researching", "qualifying"]);

export default function CampaignDetailPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const session = useSession();
  const [polling, setPolling] = useState(false);
  const q = useQuery({
    queryKey: ["campaign", id],
    queryFn: () => api<CampaignDetail>(`/campaigns/${id}`),
    refetchInterval: (query) => {
      const active = query.state.data?.companies.some((c) => IN_FLIGHT.has(c.status));
      return active || polling ? 3000 : false;
    },
  });
  const research = useMutation({
    mutationFn: () => api<{ queued: number; already_running: number; considered: number }>(`/campaigns/${id}/research`, { method: "POST", json: { scope: "pending" } }),
    onSuccess: () => { setPolling(true); setTimeout(() => setPolling(false), 30_000); qc.invalidateQueries({ queryKey: ["campaign", id] }); },
  });
  const pending = q.data?.companies.filter((c) => c.status === "pending" || c.status === "research_failed").length ?? 0;
  const inFlight = q.data?.companies.filter((c) => IN_FLIGHT.has(c.status)).length ?? 0;

  return (
    <>
      <Link href="/campaigns" className="mb-4 inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink"><ArrowLeft className="size-3.5" /> Campaigns</Link>
      {q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : q.isPending ? <Skeleton className="h-64 w-full" /> : (
        <>
          <PageHeader
            eyebrow={q.data.source_filename ? `Imported from ${q.data.source_filename}` : "Pasted list"}
            title={q.data.name}
            description={`Created ${formatDateTime(q.data.created_at)}`}
            actions={<Badge>{humanize(q.data.status)}</Badge>}
          />
          <div className="mb-6 flex flex-wrap items-center gap-3 rounded-xl border border-line bg-surface px-4 py-3 text-[13px] text-ink-2 shadow-card">
            {inFlight > 0 ? <Loader2 className="size-4 shrink-0 animate-spin text-blue-600" /> : <Microscope className="size-4 shrink-0 text-amber-600" />}
            <p className="flex-1">
              {inFlight > 0
                ? `Researching ${inFlight} ${inFlight === 1 ? "company" : "companies"} — statuses update automatically.`
                : pending > 0
                  ? `${pending} ${pending === 1 ? "company has" : "companies have"} not been researched yet. Research reads each website and public sources, verifies every quoted excerpt, and scores ICP fit.`
                  : "Every company in this campaign has been researched."}
              {research.data && research.data.queued > 0 && <span className="ml-1 text-muted">Queued {research.data.queued}.</span>}
            </p>
            {research.error && <p className="w-full text-[12.5px] text-red-600">{research.error.message}</p>}
            {can.operate(session.data?.role) && pending > 0 && (
              <Button size="sm" onClick={() => research.mutate()} loading={research.isPending}><Microscope className="size-3.5" />Research {pending}</Button>
            )}
          </div>
          <Card className="mb-6">
            <CardHeader title="Companies" description={`${plural(q.data.companies.length, "company", "companies")} in this campaign`} />
            <table className="w-full text-left text-[13.5px]">
              <thead className="border-b border-line text-[12px] text-muted">
                <tr><th className="px-5 py-2.5 font-medium">Domain</th><th className="px-5 py-2.5 font-medium">Original value</th><th className="px-5 py-2.5 font-medium">Row</th><th className="px-5 py-2.5 font-medium">ICP</th><th className="px-5 py-2.5 font-medium">Status</th></tr>
              </thead>
              <tbody className="divide-y divide-line">
                {q.data.companies.map((c) => (
                  <tr key={c.id} className="hover:bg-canvas/60">
                    <td className="px-5 py-3">
                      <Link href={`/companies/${c.id}`} className="font-medium text-ink hover:text-amber-700">{c.domain}</Link>
                      <a href={c.website_url} target="_blank" rel="noopener noreferrer" className="ml-2 inline-flex text-faint hover:text-ink" aria-label={`Open ${c.domain}`}><ExternalLink className="size-3.5" /></a>
                    </td>
                    <td className="max-w-[280px] truncate px-5 py-3 font-mono text-[12px] text-muted" title={c.raw_input}>{c.raw_input}</td>
                    <td className="tabular px-5 py-3 text-muted">{c.source_row ?? "—"}</td>
                    <td className="px-5 py-3"><IcpCell icp={c.icp} /></td>
                    <td className="px-5 py-3"><CompanyStatusBadge status={c.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
          <Card>
            <CardHeader title="Intake report" description="Every row from the original input and what happened to it." />
            <IntakeReportView report={q.data.intake_report} />
          </Card>
        </>
      )}
    </>
  );
}
