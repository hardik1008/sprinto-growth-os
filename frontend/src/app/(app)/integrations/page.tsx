"use client";

import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, KeyRound, LogIn, PlugZap, Trash2 } from "lucide-react";
import { api } from "@/lib/api";
import type { Integration } from "@/lib/types";
import { formatDateTime, humanize } from "@/lib/format";
import { can, useSession } from "@/lib/session";
import { PageHeader } from "@/components/ui/page-header";
import { Card } from "@/components/ui/card";
import { CrmOutboxCard } from "@/components/features/meetings";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input } from "@/components/ui/field";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { IntegrationStatusBadge } from "@/components/ui/status";

function ConfigureDialog({ integration, open, onOpenChange }: { integration: Integration; open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient();
  const [values, setValues] = useState<Record<string, string>>(() => ({ ...integration.config }));
  const save = useMutation({
    mutationFn: () => api<Integration>(`/integrations/${integration.key}`, { method: "PUT", json: { values } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["integrations"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      onOpenChange(false);
    },
  });
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={`Configure ${integration.name}`}
      description="Secrets are encrypted before they are stored and are never shown again.">
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        {integration.fields.map((f) => {
          const hint = f.secret && integration.secret_hints[f.key] ? `Saved value ${integration.secret_hints[f.key]} — leave empty to keep it.` : f.help ?? undefined;
          return (
            <Field key={f.key} label={`${f.label}${f.required ? "" : " (optional)"}`} htmlFor={f.key} hint={hint}>
              <Input id={f.key} type={f.secret ? "password" : "text"} autoComplete="off" placeholder={f.placeholder ?? undefined}
                value={values[f.key] ?? ""} onChange={(e) => setValues((v) => ({ ...v, [f.key]: e.target.value }))} />
            </Field>
          );
        })}
        {save.error && <p className="rounded-lg bg-red-50 px-3 py-2 text-[13px] text-red-600" role="alert">{save.error.message}</p>}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button type="submit" loading={save.isPending}>Save</Button>
        </div>
      </form>
    </Dialog>
  );
}

function ProviderCard({ i, admin }: { i: Integration; admin: boolean }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [lastTest, setLastTest] = useState<{ ok: boolean; message: string; latency_ms: number | null } | null>(null);
  const refresh = () => { qc.invalidateQueries({ queryKey: ["integrations"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); };
  const test = useMutation({
    mutationFn: () => api<{ ok: boolean; message: string; latency_ms: number | null }>(`/integrations/${i.key}/test`, { method: "POST" }),
    onSuccess: (r) => { setLastTest(r); refresh(); },
  });
  const oauth = useMutation({
    mutationFn: () => api<{ url: string }>(`/integrations/${i.key}/oauth/start`),
    onSuccess: (r) => { window.location.href = r.url; },
  });
  const remove = useMutation({ mutationFn: () => api(`/integrations/${i.key}`, { method: "DELETE" }), onSuccess: () => { setLastTest(null); refresh(); } });
  const configured = i.status !== "not_configured";

  return (
    <Card className={i.available ? "" : "bg-[#fbfaf8]"}>
      <div className="flex items-start justify-between gap-3 px-5 pt-5">
        <div className="min-w-0">
          <h3 className="text-[15px] font-semibold text-ink">{i.name}</h3>
          <div className="mt-1 flex flex-wrap gap-1">{i.capabilities.map((c) => <Badge key={c}>{humanize(c)}</Badge>)}</div>
        </div>
        {i.available ? <IntegrationStatusBadge status={i.status} /> : <Badge tone="neutral">Planned · milestone {i.available_from_milestone}</Badge>}
      </div>
      <p className="px-5 pt-3 text-[13px] leading-relaxed text-ink-2">{i.description}</p>
      <dl className="mt-3 space-y-1 px-5 text-[12px] text-muted">
        <div><dt className="inline font-medium text-ink-2">Cost: </dt><dd className="inline">{i.cost_note}</dd></div>
        <div><dt className="inline font-medium text-ink-2">Licence: </dt><dd className="inline">{i.licence}</dd></div>
        {i.available && <div><dt className="inline font-medium text-ink-2">Connection test: </dt><dd className="inline">{i.health_check_note}</dd></div>}
      </dl>
      {i.oauth && i.available && (
        <div className="mx-5 mt-3 rounded-lg bg-black/[0.03] px-3 py-2 text-[12px] text-ink-2">
          {i.oauth_connected
            ? <>Mailbox: <span className="font-mono">{i.config.account_email}</span></>
            : <>Authorised redirect URI for your OAuth client: <span className="break-all font-mono">{i.oauth_redirect_uri}</span></>}
        </div>
      )}
      {(lastTest || i.last_error || i.last_checked_at) && i.available && (
        <div className={`mx-5 mt-3 rounded-lg px-3 py-2 text-[12px] ${(lastTest ? lastTest.ok : !i.last_error) ? "bg-green-50 text-green-700" : "bg-red-50 text-red-600"}`} role="status">
          {lastTest ? `${lastTest.message}${lastTest.latency_ms !== null ? ` · ${lastTest.latency_ms} ms` : ""}` : i.last_error ?? "Last test succeeded"}
          {i.last_checked_at && <span className="block opacity-70">Checked {formatDateTime(i.last_checked_at)}</span>}
        </div>
      )}
      <div className="mt-4 flex items-center gap-2 border-t border-line px-5 py-3">
        <a href={i.docs_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1.5 text-[12px] text-muted hover:text-ink"><BookOpen className="size-3.5" />Docs</a>
        {i.available && admin && (
          <div className="ml-auto flex gap-2">
            {configured && <Button size="sm" variant="ghost" onClick={() => remove.mutate()} loading={remove.isPending} aria-label={`Remove ${i.name}`}><Trash2 className="size-3.5" /></Button>}
            {configured && <Button size="sm" variant="secondary" onClick={() => test.mutate()} loading={test.isPending}><PlugZap className="size-3.5" />Test</Button>}
            {i.oauth && configured && (
              <Button size="sm" variant={i.oauth_connected ? "secondary" : "primary"} onClick={() => oauth.mutate()} loading={oauth.isPending}>
                <LogIn className="size-3.5" />{i.oauth_connected ? "Reconnect" : "Connect Google account"}
              </Button>
            )}
            <Button size="sm" variant={configured ? "secondary" : "primary"} onClick={() => setOpen(true)}><KeyRound className="size-3.5" />{configured ? "Edit" : i.oauth ? "Set up" : "Connect"}</Button>
          </div>
        )}
      </div>
      {(test.error || oauth.error) && <p className="px-5 pb-3 text-[12px] text-red-600">{(test.error ?? oauth.error)!.message}</p>}
      {open && <ConfigureDialog integration={i} open={open} onOpenChange={setOpen} />}
    </Card>
  );
}

function OAuthResult() {
  const params = useSearchParams();
  const result = params.get("google");
  if (!result) return null;
  return result === "connected"
    ? <p className="mb-4 rounded-lg bg-green-50 px-4 py-3 text-[13px] text-green-700" role="status">Google account connected. Sending and reply sync are now available.</p>
    : <p className="mb-4 rounded-lg bg-red-50 px-4 py-3 text-[13px] text-red-700" role="alert">Google connection failed: {params.get("message") ?? "unknown error"}</p>;
}

export default function IntegrationsPage() {
  const session = useSession();
  const q = useQuery({ queryKey: ["integrations"], queryFn: () => api<Integration[]>("/integrations") });
  const admin = can.administer(session.data?.role);
  return (
    <>
      <PageHeader eyebrow="Providers" title="Integrations"
        description="Every external capability goes through a replaceable adapter. If a provider is not connected or fails, Growth OS shows that state — it never substitutes made-up data." />
      <Suspense fallback={null}><OAuthResult /></Suspense>
      {!admin && session.data && <p className="mb-4 text-[13px] text-muted">Only owners and admins can change integrations.</p>}
      {q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : q.isPending ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{Array.from({ length: 6 }).map((_, k) => <Skeleton key={k} className="h-60" />)}</div>
      ) : (
        <>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{q.data.filter((i) => i.available).map((i) => <ProviderCard key={i.key} i={i} admin={admin} />)}</div>
          <div className="mt-8"><CrmOutboxCard canOperate={can.operate(session.data?.role)} /></div>
          <h2 className="mb-3 mt-10 text-[13px] font-medium uppercase tracking-[0.1em] text-faint">Planned adapters</h2>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{q.data.filter((i) => !i.available).map((i) => <ProviderCard key={i.key} i={i} admin={admin} />)}</div>
        </>
      )}
    </>
  );
}
