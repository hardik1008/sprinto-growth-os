"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { ArrowRight, CheckCircle2, Circle, Layers, Plus } from "lucide-react";
import { api } from "@/lib/api";
import type { CompanyStatus, Dashboard } from "@/lib/types";
import { useSession } from "@/lib/session";
import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { IntegrationStatusBadge } from "@/components/ui/status";
import { ActivityFeed } from "@/components/features/activity-feed";
import { cn, plural } from "@/lib/format";

// Pipeline stages are derived purely from real company status counts.
const STAGES: { label: string; statuses: CompanyStatus[]; hint: string }[] = [
  { label: "Imported", statuses: ["pending"], hint: "Awaiting research" },
  { label: "Researching", statuses: ["researching", "qualifying"], hint: "Agents working" },
  { label: "Qualified", statuses: ["qualified", "discovering_contacts", "drafting"], hint: "Passed ICP gates" },
  { label: "Needs a human", statuses: ["needs_review", "insufficient_evidence", "awaiting_review"], hint: "Review or approve" },
  { label: "Contacted", statuses: ["approved", "sent", "replied"], hint: "First touch sent" },
  { label: "Meetings booked", statuses: ["meeting_booked"], hint: "Intro calls" },
];

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

export default function CommandCentre() {
  const session = useSession();
  const q = useQuery({ queryKey: ["dashboard"], queryFn: () => api<Dashboard>("/dashboard") });
  const first = session.data?.user.full_name.split(" ")[0];

  return (
    <>
      <PageHeader
        eyebrow={new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long" }).format(new Date())}
        title={`${greeting()}${first ? `, ${first}` : ""}`}
        description="Your outbound pipeline, from this week's websites to booked intro calls."
        actions={<Link href="/campaigns/new"><Button><Plus className="size-4" />New campaign</Button></Link>}
      />
      {q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : q.isPending ? <DashboardSkeleton /> : <Body d={q.data} />}
    </>
  );
}

function DashboardSkeleton() {
  return (
    <div className="space-y-6">
      <Skeleton className="h-[120px] w-full rounded-2xl" />
      <div className="grid gap-6 lg:grid-cols-3"><Skeleton className="h-72 lg:col-span-2" /><Skeleton className="h-72" /></div>
    </div>
  );
}

function Body({ d }: { d: Dashboard }) {
  const llm = d.integrations.find((i) => i.key === "anthropic");
  const searchReady = d.integrations.some((i) => i.capabilities.includes("web_search") && i.status === "connected");
  const setup = [
    { done: llm?.status === "connected", label: "Connect Anthropic Claude", href: "/integrations", detail: "Required for research, scoring and drafting." },
    { done: searchReady, label: "Connect a search provider", href: "/integrations", detail: "Tavily or your SearXNG instance. Without it, research is limited to company websites." },
    { done: d.companies.total > 0, label: "Import this week's companies", href: "/campaigns/new", detail: "Paste URLs or upload a CSV / Excel file." },
  ];

  return (
    <div className="space-y-6">
      <Card className="overflow-hidden">
        <div className="grid grid-cols-2 divide-line sm:grid-cols-3 lg:grid-cols-6 lg:divide-x">
          {STAGES.map((s, i) => {
            const n = s.statuses.reduce((acc, st) => acc + (d.companies.by_status[st] ?? 0), 0);
            return (
              <motion.div
                key={s.label}
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: i * 0.04, duration: 0.3 }}
                className="px-5 py-5"
              >
                <p className="text-[12px] font-medium text-muted">{s.label}</p>
                <p className={cn("tabular mt-2 font-display text-[34px] leading-none tracking-[-0.02em]", n === 0 ? "text-faint" : "text-ink")}>{n}</p>
                <p className="mt-2 text-[12px] text-faint">{s.hint}</p>
              </motion.div>
            );
          })}
        </div>
        <div className="flex flex-wrap items-center gap-x-6 gap-y-1 border-t border-line bg-[#fbfaf8] px-5 py-2.5 text-[12px] text-muted">
          <span className="tabular">{plural(d.companies.total, "company", "companies")} in workspace</span>
          <span className="tabular">{d.companies.added_last_7_days} added in the last 7 days</span>
          <span className="tabular">{plural(d.campaigns.total, "campaign")}</span>
          <span className="tabular">{plural(d.suppressions, "suppressed address or domain", "suppressed addresses or domains")}</span>
        </div>
      </Card>

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          {d.companies.total === 0 ? (
            <Card>
              <EmptyState
                icon={<Layers />}
                title="Your pipeline is empty"
                action={<Link href="/campaigns/new"><Button variant="accent"><Plus className="size-4" />Import this week&apos;s websites</Button></Link>}
                note="Nothing here is sample data. Numbers appear only once you import real companies."
              >
                Start the way you do every Monday: paste the company websites you received, or upload the spreadsheet.
                Growth OS will normalise and de-duplicate them and keep the original rows for reference.
              </EmptyState>
            </Card>
          ) : null}
          <Card>
            <CardHeader title="Recent activity" description="Every action by people and agents, from the audit trail." action={<Link href="/audit" className="text-[13px] text-muted hover:text-ink">View all</Link>} />
            {d.recent_activity.length ? <ActivityFeed items={d.recent_activity} /> : <p className="px-5 py-8 text-center text-[13px] text-muted">No activity yet.</p>}
          </Card>
        </div>

        <div className="space-y-6">
          <Card>
            <CardHeader title="Getting set up" />
            <ul className="divide-y divide-line">
              {setup.map((s) => (
                <li key={s.label}>
                  <Link href={s.href} className="group flex items-start gap-3 px-5 py-3.5 hover:bg-canvas/60">
                    {s.done ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-green-600" /> : <Circle className="mt-0.5 size-4 shrink-0 text-line-strong" />}
                    <div className="min-w-0 flex-1">
                      <p className={cn("text-[13.5px] font-medium", s.done ? "text-muted line-through decoration-line-strong" : "text-ink")}>{s.label}</p>
                      {!s.done && <p className="mt-0.5 text-[12px] leading-snug text-muted">{s.detail}</p>}
                    </div>
                    {!s.done && <ArrowRight className="mt-0.5 size-3.5 text-faint transition group-hover:translate-x-0.5 group-hover:text-ink" />}
                  </Link>
                </li>
              ))}
            </ul>
          </Card>
          <Card>
            <CardHeader title="Integrations" action={<Link href="/integrations" className="text-[13px] text-muted hover:text-ink">Manage</Link>} />
            <ul className="divide-y divide-line">
              {d.integrations.filter((i) => i.available).map((i) => (
                <li key={i.key} className="flex items-center justify-between px-5 py-2.5 text-[13px]">
                  <span className="text-ink-2">{i.name}</span>
                  <IntegrationStatusBadge status={i.status} />
                </li>
              ))}
            </ul>
          </Card>
          <Card>
            <CardHeader title="Provider usage this month" description="Recorded per call; costs are estimates where marked." />
            {d.usage_this_month.length === 0 ? (
              <p className="px-5 py-6 text-center text-[13px] text-muted">No provider calls recorded this month.</p>
            ) : (
              <ul className="divide-y divide-line">
                {d.usage_this_month.map((u) => (
                  <li key={u.provider} className="flex items-center justify-between px-5 py-2.5 text-[13px]">
                    <span className="text-ink-2">{u.provider}</span>
                    <span className="tabular text-muted">{plural(u.calls, "call")}{u.cost_usd !== null ? ` · ~$${u.cost_usd.toFixed(3)}` : ""}</span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
