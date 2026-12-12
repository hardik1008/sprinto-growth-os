"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ExternalLink, Microscope } from "lucide-react";
import { api } from "@/lib/api";
import type { CampaignDetail } from "@/lib/types";
import { formatDateTime, humanize } from "@/lib/format";
import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { CompanyStatusBadge } from "@/components/ui/status";
import { IntakeReportView } from "@/components/features/intake-report";

export default function CampaignDetailPage() {
  const { id } = useParams<{ id: string }>();
  const q = useQuery({ queryKey: ["campaign", id], queryFn: () => api<CampaignDetail>(`/campaigns/${id}`) });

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
          <div className="mb-6 flex items-start gap-3 rounded-xl border border-line bg-surface px-4 py-3 text-[13px] text-ink-2 shadow-card">
            <Microscope className="mt-0.5 size-4 shrink-0 text-amber-600" />
            <p>Company research, ICP qualification and evidence dossiers are the next pipeline stage and are not enabled in this release. Companies stay <em>Not yet researched</em> until then — no scores are shown that were not computed.</p>
          </div>
          <Card className="mb-6">
            <CardHeader title="Companies" description={`${q.data.companies.length} companies in this campaign`} />
            <table className="w-full text-left text-[13.5px]">
              <thead className="border-b border-line text-[12px] text-muted">
                <tr><th className="px-5 py-2.5 font-medium">Domain</th><th className="px-5 py-2.5 font-medium">Original value</th><th className="px-5 py-2.5 font-medium">Row</th><th className="px-5 py-2.5 font-medium">Status</th></tr>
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
