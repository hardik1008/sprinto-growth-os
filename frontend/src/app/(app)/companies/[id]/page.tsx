"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ExternalLink, FileSearch, Gauge, Target, Users } from "lucide-react";
import { api } from "@/lib/api";
import type { CompanyDetail } from "@/lib/types";
import { formatDate, formatDateTime, humanize } from "@/lib/format";
import { Card, CardHeader } from "@/components/ui/card";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { CompanyStatusBadge, RunStatusBadge } from "@/components/ui/status";

function ScorePlaceholder({ icon, title, max }: { icon: React.ReactNode; title: string; max: number }) {
  return (
    <Card className="p-5">
      <div className="flex items-center gap-2 text-[13px] font-medium text-muted [&_svg]:size-4">{icon}{title}</div>
      <div className="mt-4 flex items-baseline gap-1.5">
        <span className="font-display text-[40px] leading-none text-line-strong">—</span>
        <span className="text-[13px] text-faint">/ {max}</span>
      </div>
      <p className="mt-3 text-[12px] leading-relaxed text-muted">Not assessed. A score appears only after research has collected evidence for it; unknown criteria are never counted as zero.</p>
    </Card>
  );
}

export default function CompanyDossierPage() {
  const { id } = useParams<{ id: string }>();
  const q = useQuery({ queryKey: ["company", id], queryFn: () => api<CompanyDetail>(`/companies/${id}`) });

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
            <CompanyStatusBadge status={q.data.status} />
          </div>

          <div className="grid gap-4 md:grid-cols-3">
            <ScorePlaceholder icon={<Target />} title="ICP fit" max={100} />
            <ScorePlaceholder icon={<Gauge />} title="Buying intent" max={100} />
            <Card className="p-5">
              <div className="flex items-center gap-2 text-[13px] font-medium text-muted"><Users className="size-4" />Decision-maker</div>
              <p className="mt-4 font-display text-xl text-line-strong">Not identified</p>
              <p className="mt-3 text-[12px] leading-relaxed text-muted">People are only ever taken from a cited public source or a connected provider — never inferred.</p>
            </Card>
          </div>

          <div className="mt-6 grid gap-6 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader title="Evidence" description="Claims with source URL, quoted excerpt, publication and retrieval dates, and reliability." />
              <div className="flex flex-col items-center px-6 py-12 text-center">
                <FileSearch className="mb-3 size-6 text-faint" />
                <p className="text-[14px] font-medium text-ink">No evidence collected</p>
                <p className="mt-1 max-w-sm text-[13px] text-muted">Company research is the next pipeline stage and is not enabled in this release. Nothing is shown here until real sources have been retrieved.</p>
              </div>
            </Card>
            <div className="space-y-6">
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
