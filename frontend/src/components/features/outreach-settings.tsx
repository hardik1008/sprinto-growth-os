"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { api } from "@/lib/api";
import type { ClaimKind, OutreachSettings, ProductClaim } from "@/lib/types";
import { can, useSession } from "@/lib/session";
import { Card, CardHeader } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Textarea } from "@/components/ui/field";
import { ErrorState, TableSkeleton } from "@/components/ui/states";

const KIND_LABEL: Record<ClaimKind, string> = { positioning: "Positioning", product_claim: "Product claim", case_study: "Case study" };
const selectCls = "h-10 w-full rounded-lg border border-line bg-surface px-3 text-sm focus:border-amber-500 focus:outline-none";

function Msg({ error }: { error: Error | null }) {
  return error ? <p className="rounded-lg bg-red-50 px-3 py-2 text-[13px] text-red-600" role="alert">{error.message}</p> : null;
}

export function OutreachCard() {
  const session = useSession();
  const admin = can.administer(session.data?.role);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["outreach"], queryFn: () => api<OutreachSettings>("/workspace/outreach") });
  const [draft, setF] = useState<OutreachSettings | null>(null);
  const f = draft ?? q.data ?? null;
  const m = useMutation({
    mutationFn: () => api<OutreachSettings>("/workspace/outreach", { method: "PUT", json: { ...f, footer_preview: undefined } }),
    onSuccess: (d) => { setF(d); qc.invalidateQueries({ queryKey: ["outreach"] }); },
  });
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!f) return <Card><TableSkeleton rows={3} /></Card>;
  const set = (k: keyof OutreachSettings) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setF({ ...f, [k]: k === "meeting_minutes" || k === "daily_send_limit" ? Number(e.target.value) : e.target.value });
  return (
    <Card>
      <CardHeader title="Outreach" description="Who emails are from, the signature and opt-out line appended to every draft, and sending limits." />
      <form className="grid gap-4 p-5 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
        <Field label="Sender name" htmlFor="o-name"><Input id="o-name" value={f.sender_name} onChange={set("sender_name")} disabled={!admin} placeholder="Required before drafting" /></Field>
        <Field label="Sender title" htmlFor="o-title"><Input id="o-title" value={f.sender_title} onChange={set("sender_title")} disabled={!admin} /></Field>
        <Field label="Company" htmlFor="o-co"><Input id="o-co" value={f.sender_company} onChange={set("sender_company")} disabled={!admin} /></Field>
        <Field label="Meeting length (minutes)" htmlFor="o-min"><Input id="o-min" type="number" min={15} max={60} value={f.meeting_minutes} onChange={set("meeting_minutes")} disabled={!admin} /></Field>
        <Field label="Signature" htmlFor="o-sig" hint="Leave empty to use name, title and company."><Textarea id="o-sig" rows={3} value={f.signature} onChange={set("signature")} disabled={!admin} /></Field>
        <Field label="Opt-out line" htmlFor="o-opt" hint="Appended to every email. Check the wording with your legal team."><Textarea id="o-opt" rows={3} value={f.opt_out_line} onChange={set("opt_out_line")} disabled={!admin} /></Field>
        <Field label="Daily send limit" htmlFor="o-lim"><Input id="o-lim" type="number" min={1} max={200} value={f.daily_send_limit} onChange={set("daily_send_limit")} disabled={!admin} /></Field>
        <Field label="Follow-up after (business days)" htmlFor="o-fu" hint="Comma-separated, e.g. 3, 7. Every follow-up still needs approval.">
          <Input id="o-fu" value={f.follow_up_days.join(", ")} disabled={!admin}
            onChange={(e) => setF({ ...f, follow_up_days: e.target.value.split(",").map((x) => Number(x.trim())).filter((n) => !Number.isNaN(n) && n > 0) })} />
        </Field>
        {f.footer_preview && (
          <div className="sm:col-span-2">
            <p className="mb-1 text-[12px] font-medium text-muted">Appended to every email</p>
            <pre className="whitespace-pre-wrap rounded-lg bg-black/[0.03] p-3 font-sans text-[13px] text-ink-2">{f.footer_preview}</pre>
          </div>
        )}
        <div className="flex items-center gap-3 sm:col-span-2">
          {admin && <Button type="submit" size="sm" loading={m.isPending}>Save</Button>}
          {m.isSuccess && <span className="text-[13px] text-green-600">Saved</span>}
          <Msg error={m.error} />
        </div>
      </form>
    </Card>
  );
}

function ClaimDialog({ open, onOpenChange, claim }: { open: boolean; onOpenChange: (o: boolean) => void; claim?: ProductClaim }) {
  const qc = useQueryClient();
  const [kind, setKind] = useState<ClaimKind>(claim?.kind ?? "product_claim");
  const [title, setTitle] = useState(claim?.title ?? "");
  const [statement, setStatement] = useState(claim?.statement ?? "");
  const [url, setUrl] = useState(claim?.url ?? "");
  const [active, setActive] = useState(claim?.active ?? true);
  const m = useMutation({
    mutationFn: () => api(claim ? `/claims/${claim.id}` : "/claims", { method: claim ? "PUT" : "POST", json: { kind, title, statement, url: url || null, active } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["claims"] }); onOpenChange(false); },
  });
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={claim ? "Edit approved statement" : "Add approved statement"}
      description="Drafts may describe Sprinto only with statements in this list. Write them exactly as you are happy to see them in an email.">
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
        <Field label="Type" htmlFor="c-kind">
          <select id="c-kind" className={selectCls} value={kind} onChange={(e) => setKind(e.target.value as ClaimKind)}>
            {(Object.keys(KIND_LABEL) as ClaimKind[]).map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
          </select>
        </Field>
        <Field label="Short title" htmlFor="c-title"><Input id="c-title" value={title} onChange={(e) => setTitle(e.target.value)} required /></Field>
        <Field label="Statement" htmlFor="c-st"><Textarea id="c-st" rows={4} value={statement} onChange={(e) => setStatement(e.target.value)} required /></Field>
        <Field label="Source URL (optional)" htmlFor="c-url" hint="e.g. the public case study or product page"><Input id="c-url" value={url} onChange={(e) => setUrl(e.target.value)} /></Field>
        <label className="flex items-center gap-2 text-[13px] text-ink-2"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />Active (available to drafting)</label>
        <Msg error={m.error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button type="submit" loading={m.isPending}>Save</Button>
        </div>
      </form>
    </Dialog>
  );
}

export function ClaimsCard() {
  const session = useSession();
  const admin = can.administer(session.data?.role);
  const q = useQuery({ queryKey: ["claims"], queryFn: () => api<ProductClaim[]>("/claims") });
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<ProductClaim | undefined>();
  return (
    <Card>
      <CardHeader title="Approved Sprinto statements" description="Positioning lines, product claims and public case studies. Starts empty: nothing about Sprinto is invented, and drafting is blocked until at least one exists."
        action={admin ? <Button size="sm" onClick={() => { setEditing(undefined); setOpen(true); }}><Plus className="size-3.5" />Add</Button> : undefined} />
      {q.error ? <ErrorState error={q.error} onRetry={() => q.refetch()} /> : q.isPending ? <TableSkeleton rows={2} /> : q.data.length === 0 ? (
        <p className="px-5 pb-6 text-[13px] text-muted">No approved statements yet. Add the claims you are comfortable seeing in a first email, such as what Sprinto automates and which public case studies may be cited.</p>
      ) : (
        <ul className="divide-y divide-line border-t border-line">
          {q.data.map((c) => (
            <li key={c.id} className="flex items-start justify-between gap-4 px-5 py-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <p className="text-[13.5px] font-medium text-ink">{c.title}</p>
                  <Badge>{KIND_LABEL[c.kind]}</Badge>
                  {!c.active && <Badge tone="amber">Inactive</Badge>}
                </div>
                <p className="mt-1 text-[13px] text-ink-2">{c.statement}</p>
                {c.url && <a href={c.url} target="_blank" rel="noopener noreferrer" className="mt-1 block text-[12px] text-muted hover:text-ink">{c.url}</a>}
              </div>
              {admin && <Button size="sm" variant="ghost" onClick={() => { setEditing(c); setOpen(true); }}>Edit</Button>}
            </li>
          ))}
        </ul>
      )}
      {open && <ClaimDialog key={editing?.id ?? "new"} open={open} onOpenChange={setOpen} claim={editing} />}
    </Card>
  );
}
