"use client";

import Link from "next/link";
import { useState } from "react";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle, ArrowLeft, CheckCircle2, ExternalLink, History, Loader2, Pencil, RefreshCw, Send, ShieldCheck,
  UserRound, XCircle,
} from "lucide-react";
import { api } from "@/lib/api";
import type { DraftDetail, DraftVersion } from "@/lib/types";
import { cn, formatDate, formatDateTime } from "@/lib/format";
import { can, useSession } from "@/lib/session";
import { Card, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Textarea } from "@/components/ui/field";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { emailMeta } from "@/components/features/contacts";
import { draftStatusMeta } from "@/components/features/drafts";

function Quality({ v }: { v: DraftVersion }) {
  return (
    <Card>
      <CardHeader title="Quality" description="Target 90. Code scores factual grounding, length, CTA and voice; a separate model call judges the rest." />
      <div className="px-5 pb-2">
        <span className="tabular font-display text-[36px] leading-none text-ink">{v.quality_score?.toFixed(0) ?? "—"}</span>
        <span className="ml-1 text-[13px] text-faint">/ 100</span>
      </div>
      <ul className="divide-y divide-line">
        {v.quality_breakdown.map((r) => (
          <li key={r.key} className="flex items-start justify-between gap-3 px-5 py-2.5 text-[12.5px]">
            <span><span className="font-medium text-ink-2">{r.label}</span> <span className="text-muted">— {r.reason}</span>
              <Badge className="ml-1.5" tone="neutral">{r.method}</Badge></span>
            <span className="tabular shrink-0 text-ink">{r.score ?? "—"} / {r.max}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export default function DraftReviewPage() {
  const { id } = useParams<{ id: string }>();
  const qc = useQueryClient();
  const session = useSession();
  const operate = can.operate(session.data?.role);
  const q = useQuery({
    queryKey: ["draft", id],
    queryFn: () => api<DraftDetail>(`/drafts/${id}`),
    refetchInterval: (query) => (query.state.data?.status === "generating" ? 2500 : false),
  });
  const [shown, setShown] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [dialog, setDialog] = useState<null | "approve" | "reject" | "regenerate" | "recipient" | "revoke">(null);
  const [reason, setReason] = useState("");
  const [recipient, setRecipient] = useState("");
  const d = q.data;
  const current = d?.versions.find((v) => v.id === d.current?.id);
  const v = d?.versions.find((x) => x.id === shown) ?? current;

  const done = (data: unknown) => {
    qc.setQueryData(["draft", id], data);
    qc.invalidateQueries({ queryKey: ["drafts"] });
    setDialog(null); setReason(""); setEditing(false); setShown(null);
  };
  const act = useMutation({
    mutationFn: ({ path, json }: { path: string; json: unknown }) => api<DraftDetail>(`/drafts/${id}/${path}`, { method: "POST", json }),
    onSuccess: (data, vars) => {
      if (vars.path === "regenerate") { setDialog(null); setReason(""); q.refetch(); return; }
      done(data);
    },
  });

  const send = useMutation({
    mutationFn: () => api<{ message_id: string; thread_id: string | null }>(`/drafts/${id}/send`, { method: "POST" }),
    onSettled: () => { q.refetch(); qc.invalidateQueries({ queryKey: ["drafts"] }); },
  });

  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!d) return <Skeleton className="h-96 w-full" />;
  const needsReason = (current?.hard_failures.length ?? 0) > 0 || d.recipient_gate.verdict === "override";
  const isCurrent = v?.id === current?.id;
  const hooks = d.brief.hooks ?? [];

  return (
    <>
      <Link href="/review" className="mb-4 inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink"><ArrowLeft className="size-3.5" /> Review Studio</Link>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="mb-1.5 text-[12px] font-medium uppercase tracking-[0.12em] text-amber-600">{d.kind === "first_touch" ? "First-touch email" : `Follow-up ${d.kind === "follow_up_1" ? 1 : 2}`}</p>
          <h1 className="font-display text-[28px] leading-tight text-ink">
            <Link href={`/companies/${d.company.id}`} className="hover:text-amber-700">{d.company.display_name ?? d.company.domain}</Link>
          </h1>
          <p className="mt-1 text-[13px] text-muted">To {d.contact.full_name}, {d.contact.title}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={draftStatusMeta[d.status].tone} dot>{draftStatusMeta[d.status].label}</Badge>
          {d.approval_valid ? <Badge tone="green"><ShieldCheck className="size-3" />Approved v{current?.version_no}</Badge>
            : d.approval_state.startsWith("Approval invalidated") && <Badge tone="red">{d.approval_state}</Badge>}
        </div>
      </div>

      {d.status === "generating" && (
        <p className="mb-6 flex items-center gap-2 rounded-xl bg-blue-50/60 px-4 py-3 text-[13px] text-blue-600"><Loader2 className="size-4 animate-spin" />Drafting and evaluating — this page updates by itself.</p>
      )}
      {d.error && <p className="mb-6 rounded-xl bg-red-50 px-4 py-3 text-[13px] text-red-700">{d.error}</p>}
      {d.rejected_reason && <p className="mb-6 rounded-xl bg-black/[0.03] px-4 py-3 text-[13px] text-ink-2">Rejected: {d.rejected_reason}</p>}
      {act.error && <p className="mb-6 rounded-xl bg-red-50 px-4 py-3 text-[13px] text-red-700" role="alert">{act.error.message}</p>}

      {!v ? <Card className="p-8 text-center text-[13px] text-muted">No version yet.</Card> : (
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="space-y-6 lg:col-span-2">
            <Card>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-5 py-3">
                <div className="text-[12.5px] text-muted">
                  <span className="font-medium text-ink-2">v{v.version_no}</span> · {v.author === "agent" ? `drafted by ${v.model ?? "model"}` : "edited by a person"} · {formatDateTime(v.created_at)}
                  {!isCurrent && <Badge className="ml-2" tone="amber">Older version</Badge>}
                </div>
                <div className="flex items-center gap-1.5 text-[12px] text-muted">
                  To <span className="font-mono text-ink-2">{v.to_email ?? "no address"}</span>
                  <Badge tone={emailMeta[d.contact.email_status].tone}>{emailMeta[d.contact.email_status].label}</Badge>
                </div>
              </div>
              {editing ? (
                <form className="space-y-3 p-5" onSubmit={(e) => { e.preventDefault(); act.mutate({ path: "edit", json: { base_version_id: current!.id, subject, body_text: body } }); }}>
                  <Field label="Subject" htmlFor="subj"><Input id="subj" value={subject} onChange={(e) => setSubject(e.target.value)} /></Field>
                  <Field label="Body" htmlFor="body" hint="Saving creates a new version and re-runs every check. Any earlier approval stops counting.">
                    <Textarea id="body" rows={16} value={body} onChange={(e) => setBody(e.target.value)} className="font-sans text-[14px] leading-relaxed" />
                  </Field>
                  <div className="flex gap-2">
                    <Button type="submit" loading={act.isPending}>Save as new version</Button>
                    <Button type="button" variant="ghost" onClick={() => setEditing(false)}>Cancel</Button>
                  </div>
                </form>
              ) : (
                <div className="p-5">
                  <p className="text-[15px] font-medium text-ink">{v.subject}</p>
                  <pre className="mt-4 whitespace-pre-wrap font-sans text-[14px] leading-relaxed text-ink-2">{v.body_text}</pre>
                </div>
              )}
              {operate && isCurrent && !editing && ["needs_review", "approved", "failed", "rejected"].includes(d.status) && (
                <div className="flex flex-wrap gap-2 border-t border-line px-5 py-3">
                  {d.status === "needs_review" && (
                    <Button onClick={() => (needsReason ? setDialog("approve") : act.mutate({ path: "approve", json: { version_id: current!.id } }))}
                      loading={act.isPending} disabled={d.recipient_gate.verdict === "blocked"}>
                      <CheckCircle2 className="size-4" />Approve v{current!.version_no}
                    </Button>
                  )}
                  {d.status === "approved" && <Button variant="secondary" onClick={() => setDialog("revoke")}>Revoke approval</Button>}
                  {["needs_review", "approved"].includes(d.status) && <Button variant="secondary" onClick={() => { setSubject(current!.subject); setBody(current!.body_text); setEditing(true); }}><Pencil className="size-4" />Edit</Button>}
                  <Button variant="secondary" onClick={() => setDialog("regenerate")}><RefreshCw className="size-4" />Regenerate</Button>
                  {["needs_review", "approved"].includes(d.status) && d.alternatives.length > 0 && (
                    <Button variant="secondary" onClick={() => setDialog("recipient")}><UserRound className="size-4" />Change recipient</Button>
                  )}
                  {d.status !== "rejected" && <Button variant="ghost" onClick={() => setDialog("reject")}><XCircle className="size-4" />Reject</Button>}
                </div>
              )}
              {d.status === "approved" && isCurrent && (
                <div className="border-t border-line px-5 py-3">
                  {d.send_check.ok ? (
                    <div className="flex flex-wrap items-center gap-3">
                      {operate && <Button onClick={() => send.mutate()} loading={send.isPending}><Send className="size-4" />Send from {d.send_check.mailbox}</Button>}
                      <span className="text-[12px] text-muted">Approval, content hash, recipient, suppression and the daily limit are checked again at the moment of sending.</span>
                    </div>
                  ) : (
                    <div className="text-[12.5px] text-muted">
                      <p className="flex items-center gap-2 font-medium text-ink-2"><Send className="size-3.5" />Not sendable yet</p>
                      <ul className="mt-1 list-disc pl-5">{d.send_check.reasons.map((r) => <li key={r}>{r}{r.includes("mailbox") && <> — <Link href="/integrations" className="underline">Integrations</Link></>}</li>)}</ul>
                    </div>
                  )}
                  {d.message?.status === "failed" && <p className="mt-2 text-[12.5px] text-red-600">Last attempt failed, nothing was sent: {d.message.error}</p>}
                  {d.message?.status === "sending" && <p className="mt-2 text-[12.5px] text-amber-700">A send was interrupted; the mailbox sync is checking whether it went out. It will not be sent twice.</p>}
                  {send.error && <p className="mt-2 text-[12.5px] text-red-600" role="alert">{send.error.message}</p>}
                </div>
              )}
              {d.status === "sent" && (
                <p className="flex items-center gap-2 border-t border-line px-5 py-3 text-[12.5px] text-green-700">
                  <CheckCircle2 className="size-3.5" />Sent {d.message ? formatDateTime(d.message.occurred_at) : ""}.
                  {d.thread_id && <Link href={`/conversations/${d.thread_id}`} className="ml-1 underline">Open conversation</Link>}
                </p>
              )}
            </Card>

            {v.hard_failures.length > 0 && (
              <Card className="border-red-100">
                <CardHeader title={<span className="flex items-center gap-2 text-red-700"><AlertTriangle className="size-4" />Hard failures</span>}
                  description="These block approval unless you record why you accept them." />
                <ul className="space-y-2 px-5 pb-5">
                  {v.hard_failures.map((f, i) => (
                    <li key={i} className="rounded-lg bg-red-50 px-3 py-2 text-[13px] text-red-800"><span className="font-medium">{f.code.replace(/_/g, " ")}:</span> {f.detail}</li>
                  ))}
                </ul>
              </Card>
            )}

            <Card>
              <CardHeader title="Claims and their sources" description="Every factual statement the draft makes, with the evidence (E) or approved Sprinto statement (P) it rests on." />
              <ul className="divide-y divide-line">
                {v.claims.map((c, i) => (
                  <li key={i} className="px-5 py-2.5 text-[13px]">
                    <span className="text-ink-2">{c.text}</span>
                    <span className="ml-2">{c.refs.length ? c.refs.map((r) => <Badge key={r} className="mr-1" tone={r.startsWith("E") ? "blue" : "amber"}>{r}</Badge>) : <Badge tone="red">no source</Badge>}</span>
                  </li>
                ))}
              </ul>
            </Card>

            {(v.learning_rules?.length ?? 0) > 0 && (
              <Card>
                <CardHeader title="Writing rules used" description="Active Learning Lab rules given to the model when this version was written." />
                <ul className="space-y-1.5 px-5 pb-5 text-[13px]">
                  {v.learning_rules.map((r) => <li key={r.id} className="text-ink-2"><span className="text-faint">v{r.version} · </span>{r.text}</li>)}
                </ul>
              </Card>
            )}
          </div>

          <div className="space-y-6">
            <Card className={cn("p-5", d.recipient_gate.verdict === "blocked" ? "border-red-100" : d.recipient_gate.verdict === "override" ? "border-amber-100" : "")}>
              <p className="text-[13px] font-medium text-ink">Recipient check</p>
              <p className={cn("mt-1 text-[12.5px]", d.recipient_gate.verdict === "ok" ? "text-green-700" : d.recipient_gate.verdict === "override" ? "text-amber-700" : "text-red-700")}>{d.recipient_gate.reason}</p>
            </Card>
            <Quality v={v} />
            <Card>
              <CardHeader title="Personalisation brief" description={d.brief.angle} />
              <ul className="divide-y divide-line">
                {hooks.map((h) => (
                  <li key={h.ref} className="px-5 py-2.5 text-[12.5px]">
                    <p><Badge tone="blue" className="mr-1.5">{h.ref}</Badge><span className="text-ink-2">{h.claim}</span></p>
                    <blockquote className="mt-1 border-l-2 border-amber-200 pl-2 text-muted">“{h.excerpt}”</blockquote>
                    {h.source_url && <a href={h.source_url} target="_blank" rel="noopener noreferrer" className="mt-1 inline-flex items-center gap-1 text-faint hover:text-ink">{new URL(h.source_url).hostname}<ExternalLink className="size-3" /></a>}
                    {h.published_at && <span className="ml-2 text-faint">{formatDate(h.published_at)}</span>}
                  </li>
                ))}
              </ul>
            </Card>
            <Card>
              <CardHeader title={<span className="flex items-center gap-2"><History className="size-4" />Versions</span>} />
              <ul className="divide-y divide-line">
                {d.versions.map((x) => (
                  <li key={x.id}>
                    <button onClick={() => setShown(x.id === current?.id ? null : x.id)} className={cn("flex w-full items-center justify-between px-5 py-2.5 text-left text-[12.5px] hover:bg-canvas/60", x.id === v.id && "bg-amber-50/50")}>
                      <span>v{x.version_no} · {x.author} {x.note ? <span className="text-faint">· {x.note.slice(0, 40)}</span> : null}</span>
                      <span className="flex items-center gap-1.5">
                        {x.approval && <ShieldCheck className="size-3.5 text-green-600" />}
                        <span className="tabular text-ink">{x.quality_score?.toFixed(0) ?? "—"}</span>
                        {x.hard_failures.length > 0 && <AlertTriangle className="size-3.5 text-red-500" />}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
              <p className="border-t border-line px-5 py-2.5 font-mono text-[10.5px] text-faint" title="Approval binds to this hash">sha256 {v.content_sha256.slice(0, 16)}…</p>
            </Card>
          </div>
        </div>
      )}

      <Dialog open={dialog === "approve"} onOpenChange={(o) => !o && setDialog(null)} title="Approve with a reason"
        description="This version has hard failures or an unverified recipient. Your reason is stored with the approval and in the audit trail.">
        <Textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why this is acceptable to send" />
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setDialog(null)}>Cancel</Button>
          <Button onClick={() => act.mutate({ path: "approve", json: { version_id: current!.id, override_reason: reason } })} loading={act.isPending} disabled={reason.trim().length < 10}>Approve</Button>
        </div>
      </Dialog>
      <Dialog open={dialog === "reject" || dialog === "revoke"} onOpenChange={(o) => !o && setDialog(null)} title={dialog === "reject" ? "Reject draft" : "Revoke approval"}
        description="A reason is required and recorded.">
        <Textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setDialog(null)}>Cancel</Button>
          <Button variant="danger" onClick={() => act.mutate({ path: dialog!, json: { reason } })} loading={act.isPending} disabled={reason.trim().length < 3}>{dialog === "reject" ? "Reject" : "Revoke"}</Button>
        </div>
      </Dialog>
      <Dialog open={dialog === "regenerate"} onOpenChange={(o) => !o && setDialog(null)} title="Regenerate"
        description="The agent writes a new version from the same brief. Any approval stops counting.">
        <Textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Optional instruction, e.g. lead with the ISO 27001 hire" />
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setDialog(null)}>Cancel</Button>
          <Button onClick={() => act.mutate({ path: "regenerate", json: { instruction: reason || null } })} loading={act.isPending}>Regenerate</Button>
        </div>
      </Dialog>
      <Dialog open={dialog === "recipient"} onOpenChange={(o) => !o && setDialog(null)} title="Change recipient"
        description="Creates a new version addressed to the chosen person and re-runs every check.">
        <div className="space-y-2">
          {d.alternatives.map((a) => (
            <label key={a.id} className="flex items-center gap-3 rounded-lg border border-line px-3 py-2 text-[13px]">
              <input type="radio" name="rcpt" value={a.id} checked={recipient === a.id} onChange={() => setRecipient(a.id)} />
              <span className="flex-1">{a.full_name} <span className="text-muted">· {a.title}</span></span>
              <Badge tone={emailMeta[a.email_status].tone}>{emailMeta[a.email_status].label}</Badge>
            </label>
          ))}
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setDialog(null)}>Cancel</Button>
          <Button onClick={() => act.mutate({ path: "recipient", json: { base_version_id: current!.id, contact_id: recipient } })} loading={act.isPending} disabled={!recipient}>Change</Button>
        </div>
      </Dialog>
    </>
  );
}
