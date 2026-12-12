"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldBan, Trash2, UserPlus } from "lucide-react";
import { api } from "@/lib/api";
import type { Member, Role, SuppressionEntry } from "@/lib/types";
import { formatDate, formatDateTime, humanize } from "@/lib/format";
import { can, useSession } from "@/lib/session";
import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input } from "@/components/ui/field";
import { ErrorState, TableSkeleton } from "@/components/ui/states";
import { ClaimsCard, OutreachCard } from "@/components/features/outreach-settings";
import { MeetingRulesCard } from "@/components/features/meetings";

const ROLES: Role[] = ["owner", "admin", "growth_lead", "reviewer", "viewer"];
const select = "h-10 w-full rounded-lg border border-line bg-surface px-3 text-sm focus:border-amber-500 focus:outline-none";

function Msg({ error }: { error: Error | null }) {
  return error ? <p className="rounded-lg bg-red-50 px-3 py-2 text-[13px] text-red-600" role="alert">{error.message}</p> : null;
}

function WorkspaceCard() {
  const session = useSession();
  const qc = useQueryClient();
  const ws = session.data!.workspace;
  const admin = can.administer(session.data?.role);
  const [name, setName] = useState(ws.name);
  const [tz, setTz] = useState(ws.timezone);
  const m = useMutation({
    mutationFn: () => api("/workspace", { method: "PATCH", json: { name, timezone: tz } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["session"] }),
  });
  return (
    <Card>
      <CardHeader title="Workspace" description="The time zone is used for business-day cadences and meeting slots." />
      <form className="grid gap-4 p-5 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
        <Field label="Name" htmlFor="ws-name"><Input id="ws-name" value={name} onChange={(e) => setName(e.target.value)} disabled={!admin} /></Field>
        <Field label="Time zone (IANA)" htmlFor="ws-tz"><Input id="ws-tz" value={tz} onChange={(e) => setTz(e.target.value)} disabled={!admin} /></Field>
        <div className="flex items-center gap-3 sm:col-span-2">
          {admin && <Button type="submit" size="sm" loading={m.isPending}>Save</Button>}
          {m.isSuccess && <span className="text-[13px] text-green-600">Saved</span>}
          <Msg error={m.error} />
        </div>
      </form>
    </Card>
  );
}

function MembersCard() {
  const session = useSession();
  const qc = useQueryClient();
  const admin = can.administer(session.data?.role);
  const q = useQuery({ queryKey: ["members"], queryFn: () => api<Member[]>("/workspace/members") });
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ email: "", full_name: "", role: "growth_lead" as Role, temporary_password: "" });
  const add = useMutation({
    mutationFn: () => api("/workspace/members", { method: "POST", json: form }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["members"] }); setOpen(false); setForm({ email: "", full_name: "", role: "growth_lead", temporary_password: "" }); },
  });
  const role = useMutation({
    mutationFn: (v: { user_id: string; role: Role }) => api(`/workspace/members/${v.user_id}`, { method: "PATCH", json: { role: v.role } }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["members"] }),
  });
  return (
    <Card>
      <CardHeader title="Members" description="Roles control who can import, approve, send and manage credentials."
        action={admin ? <Button size="sm" variant="secondary" onClick={() => setOpen(true)}><UserPlus className="size-3.5" />Add member</Button> : null} />
      {q.error ? <div className="p-5"><ErrorState error={q.error} /></div> : q.isPending ? <TableSkeleton rows={2} /> : (
        <table className="w-full text-left text-[13.5px]">
          <thead className="border-b border-line text-[12px] text-muted"><tr><th className="px-5 py-2.5 font-medium">Name</th><th className="px-5 py-2.5 font-medium">Role</th><th className="px-5 py-2.5 font-medium">Last sign-in</th></tr></thead>
          <tbody className="divide-y divide-line">
            {q.data.map((m) => (
              <tr key={m.user_id}>
                <td className="px-5 py-3"><p className="font-medium text-ink">{m.full_name}</p><p className="text-[12px] text-muted">{m.email}</p></td>
                <td className="px-5 py-3">
                  {admin && m.user_id !== session.data?.user.id ? (
                    <select aria-label={`Role for ${m.full_name}`} className={`${select} h-8 w-40 text-[13px]`} value={m.role} onChange={(e) => role.mutate({ user_id: m.user_id, role: e.target.value as Role })}>
                      {ROLES.map((r) => <option key={r} value={r}>{humanize(r)}</option>)}
                    </select>
                  ) : <Badge>{humanize(m.role)}</Badge>}
                </td>
                <td className="px-5 py-3 text-muted">{formatDateTime(m.last_login_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {role.error && <div className="px-5 pb-4"><Msg error={role.error} /></div>}
      <Dialog open={open} onOpenChange={setOpen} title="Add member" description="Share the temporary password with them securely; they sign in with it.">
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
          <Field label="Full name" htmlFor="m-name"><Input id="m-name" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></Field>
          <Field label="Email" htmlFor="m-email"><Input id="m-email" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
          <Field label="Role" htmlFor="m-role">
            <select id="m-role" className={select} value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>
              {ROLES.map((r) => <option key={r} value={r}>{humanize(r)}</option>)}
            </select>
          </Field>
          <Field label="Temporary password" htmlFor="m-pw" hint="At least 12 characters."><Input id="m-pw" type="password" autoComplete="new-password" value={form.temporary_password} onChange={(e) => setForm({ ...form, temporary_password: e.target.value })} /></Field>
          <Msg error={add.error} />
          <div className="flex justify-end gap-2"><Button type="button" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button><Button type="submit" loading={add.isPending}>Add member</Button></div>
        </form>
      </Dialog>
    </Card>
  );
}

function SuppressionCard() {
  const session = useSession();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["suppressions"], queryFn: () => api<SuppressionEntry[]>("/workspace/suppressions") });
  const [value, setValue] = useState("");
  const [note, setNote] = useState("");
  const add = useMutation({
    mutationFn: () => api("/workspace/suppressions", { method: "POST", json: value.includes("@") ? { email: value.trim(), note: note || null } : { domain: value.trim(), note: note || null } }),
    onSuccess: () => { setValue(""); setNote(""); qc.invalidateQueries({ queryKey: ["suppressions"] }); qc.invalidateQueries({ queryKey: ["dashboard"] }); },
  });
  const del = useMutation({
    mutationFn: (id: string) => api(`/workspace/suppressions/${id}`, { method: "DELETE" }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["suppressions"] }),
  });
  const operator = can.operate(session.data?.role);
  const admin = can.administer(session.data?.role);
  return (
    <Card>
      <CardHeader title="Suppression list" description="Addresses and domains that must never be contacted. Checked at import and immediately before every send." />
      {operator && (
        <form className="flex flex-wrap items-end gap-3 border-b border-line p-5" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
          <div className="min-w-[220px] flex-1"><Field label="Email or domain" htmlFor="sup-v"><Input id="sup-v" value={value} onChange={(e) => setValue(e.target.value)} placeholder="name@company.com or company.com" /></Field></div>
          <div className="min-w-[180px] flex-1"><Field label="Note (optional)" htmlFor="sup-n"><Input id="sup-n" value={note} onChange={(e) => setNote(e.target.value)} /></Field></div>
          <Button type="submit" variant="secondary" loading={add.isPending} disabled={!value.trim()}><ShieldBan className="size-4" />Suppress</Button>
          <div className="w-full"><Msg error={add.error} /></div>
        </form>
      )}
      {q.error ? <div className="p-5"><ErrorState error={q.error} /></div> : q.isPending ? <TableSkeleton rows={2} /> : q.data.length === 0 ? (
        <p className="px-5 py-8 text-center text-[13px] text-muted">No suppressed addresses or domains.</p>
      ) : (
        <ul className="divide-y divide-line">
          {q.data.map((s) => (
            <li key={s.id} className="flex items-center gap-3 px-5 py-3 text-[13px]">
              <span className="font-medium text-ink">{s.email?.startsWith("sha256:") ? <span title={s.email}>Erased person <span className="font-normal text-faint">(address kept only as a hash)</span></span> : s.email ?? s.domain}</span>
              <Badge tone={s.reason === "manual" ? "neutral" : "red"}>{humanize(s.reason)}</Badge>
              {s.note && <span className="truncate text-muted">{s.note}</span>}
              <span className="ml-auto text-[12px] text-faint">{formatDate(s.created_at)}</span>
              {admin && s.reason === "manual" && <Button size="sm" variant="ghost" aria-label="Remove" onClick={() => del.mutate(s.id)}><Trash2 className="size-3.5" /></Button>}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export default function SettingsPage() {
  const session = useSession();
  if (!session.data) return null;
  return (
    <>
      <PageHeader eyebrow="Workspace" title="Settings" />
      <div className="space-y-6">
        <WorkspaceCard />
        <OutreachCard />
        <MeetingRulesCard admin={can.administer(session.data?.role)} />
        <ClaimsCard />
        <MembersCard />
        <SuppressionCard />
      </div>
    </>
  );
}
