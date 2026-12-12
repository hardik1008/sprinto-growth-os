"use client";

import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { z } from "zod";
import { ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import type { Session } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";

const loginSchema = z.object({
  email: z.string().email("Enter a valid email"),
  password: z.string().min(1, "Enter your password"),
});
const registerSchema = z.object({
  full_name: z.string().min(1, "Enter your name").max(200),
  workspace_name: z.string().min(1, "Name your workspace").max(200),
  email: z.string().email("Enter a valid email"),
  password: z.string().min(12, "Use at least 12 characters"),
});
type LoginValues = z.infer<typeof loginSchema>;
type RegisterValues = z.infer<typeof registerSchema>;

function safeNext(next: string | null): string {
  return next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
}

function LoginForm({ onDone }: { onDone: (s: Session) => void }) {
  const [error, setError] = useState<string | null>(null);
  const f = useForm<LoginValues>({ resolver: zodResolver(loginSchema) });
  const submit = f.handleSubmit(async (v) => {
    setError(null);
    try {
      onDone(await api<Session>("/auth/login", { method: "POST", json: v }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Sign-in failed");
    }
  });
  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      <Field label="Work email" htmlFor="email" error={f.formState.errors.email?.message}>
        <Input id="email" type="email" autoComplete="email" {...f.register("email")} />
      </Field>
      <Field label="Password" htmlFor="password" error={f.formState.errors.password?.message}>
        <Input id="password" type="password" autoComplete="current-password" {...f.register("password")} />
      </Field>
      {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-[13px] text-red-600" role="alert">{error}</p>}
      <Button type="submit" className="w-full" loading={f.formState.isSubmitting}>Sign in</Button>
    </form>
  );
}

function RegisterForm({ onDone }: { onDone: (s: Session) => void }) {
  const [error, setError] = useState<string | null>(null);
  const f = useForm<RegisterValues>({ resolver: zodResolver(registerSchema) });
  const submit = f.handleSubmit(async (v) => {
    setError(null);
    try {
      onDone(await api<Session>("/auth/register", { method: "POST", json: v }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Registration failed");
    }
  });
  const err = f.formState.errors;
  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Your name" htmlFor="full_name" error={err.full_name?.message}>
          <Input id="full_name" autoComplete="name" {...f.register("full_name")} />
        </Field>
        <Field label="Workspace name" htmlFor="workspace_name" error={err.workspace_name?.message}>
          <Input id="workspace_name" {...f.register("workspace_name")} />
        </Field>
      </div>
      <Field label="Work email" htmlFor="email" error={err.email?.message}>
        <Input id="email" type="email" autoComplete="email" {...f.register("email")} />
      </Field>
      <Field label="Password" htmlFor="password" error={err.password?.message} hint="At least 12 characters.">
        <Input id="password" type="password" autoComplete="new-password" {...f.register("password")} />
      </Field>
      {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-[13px] text-red-600" role="alert">{error}</p>}
      <Button type="submit" className="w-full" loading={f.formState.isSubmitting}>Create workspace</Button>
    </form>
  );
}

function AuthCard() {
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const reg = useQuery({ queryKey: ["registration-status"], queryFn: () => api<{ open: boolean; has_users: boolean }>("/auth/registration-status") });
  const [mode, setMode] = useState<"login" | "register" | null>(null);
  const effective = mode ?? (reg.data && !reg.data.has_users ? "register" : "login");

  function done(s: Session) {
    qc.setQueryData(["session"], s);
    router.replace(safeNext(params.get("next")));
  }

  return (
    <div className="w-full max-w-[420px]">
      <div className="mb-8">
        <p className="mb-2 text-[12px] font-medium uppercase tracking-[0.14em] text-amber-600">Sprinto Growth OS</p>
        <h1 className="font-display text-[34px] leading-[1.1] tracking-[-0.02em] text-ink">
          {effective === "register" ? "Set up your workspace" : "Welcome back"}
        </h1>
        <p className="mt-2 text-[14px] text-muted">
          {effective === "register"
            ? "You are the first person here. Your account becomes the workspace owner."
            : "Sign in to continue to your outbound workspace."}
        </p>
      </div>
      <div className="rounded-2xl border border-line bg-surface p-6 shadow-pop">
        {reg.isPending ? (
          <div className="h-56 animate-pulse rounded-lg bg-black/[0.03]" />
        ) : reg.error ? (
          <p className="text-sm text-red-600" role="alert">Cannot reach the API: {reg.error.message}</p>
        ) : effective === "register" ? <RegisterForm onDone={done} /> : <LoginForm onDone={done} />}
      </div>
      {reg.data?.open && reg.data.has_users && (
        <button
          className="mt-4 text-[13px] text-muted underline-offset-2 hover:text-ink hover:underline"
          onClick={() => setMode(effective === "login" ? "register" : "login")}
        >
          {effective === "login" ? "Create a new workspace instead" : "I already have an account"}
        </button>
      )}
    </div>
  );
}

export default function LoginPage() {
  return (
    <div className="grid min-h-screen lg:grid-cols-[1fr_minmax(0,560px)]">
      <section className="relative hidden overflow-hidden border-r border-line bg-[#fbfaf8] lg:flex lg:flex-col lg:justify-between lg:p-14">
        <div className="pointer-events-none absolute -left-40 -top-40 size-[520px] rounded-full bg-amber-50 blur-3xl" aria-hidden />
        <div className="relative flex items-center gap-2.5">
          <div className="grid size-9 place-items-center rounded-lg bg-ink text-white"><span className="font-display italic">G</span></div>
          <span className="text-[14px] font-semibold text-ink">Sprinto Growth OS</span>
        </div>
        <div className="relative max-w-lg">
          <h2 className="font-display text-[44px] leading-[1.05] tracking-[-0.025em] text-ink">
            Every recommendation,<br /><em className="text-amber-600">traceable to its source.</em>
          </h2>
          <p className="mt-5 text-[15px] leading-relaxed text-ink-2">
            Research companies, qualify against Sprinto&apos;s ICP, find the right decision-maker and draft outreach —
            with the evidence behind every score and a human approving every first touch.
          </p>
        </div>
        <div className="relative flex items-center gap-2 text-[13px] text-muted">
          <ShieldCheck className="size-4 text-green-600" /> Credentials are encrypted at rest and never sent to the browser.
        </div>
      </section>
      <section className="flex items-center justify-center px-6 py-16">
        <Suspense fallback={null}>
          <AuthCard />
        </Suspense>
      </section>
    </div>
  );
}
