"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import * as Menu from "@radix-ui/react-dropdown-menu";
import { ChevronsUpDown, LogOut } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { cn, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { NAV } from "./nav";
import { Skeleton } from "@/components/ui/states";

function Brand() {
  return (
    <div className="flex items-center gap-2.5 px-2">
      <div className="grid size-8 place-items-center rounded-lg bg-ink text-[13px] font-semibold text-white shadow-card">
        <span className="font-display italic">G</span>
      </div>
      <div className="leading-tight">
        <p className="text-[13px] font-semibold tracking-[-0.01em] text-ink">Sprinto Growth OS</p>
        <p className="text-[11px] text-muted">Outbound intelligence</p>
      </div>
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const qc = useQueryClient();
  const session = useSession();

  const unauthenticated = session.error instanceof ApiError && session.error.status === 401;
  useEffect(() => {
    if (unauthenticated) router.replace(`/login?next=${encodeURIComponent(pathname)}`);
  }, [unauthenticated, router, pathname]);

  async function signOut() {
    await api("/auth/logout", { method: "POST" });
    qc.clear();
    router.replace("/login");
  }

  if (session.isPending || unauthenticated) {
    return (
      <div className="grid min-h-screen place-items-center">
        <Skeleton className="h-6 w-40" />
      </div>
    );
  }
  if (session.error) {
    return (
      <div className="grid min-h-screen place-items-center p-6 text-center text-sm text-red-600">
        The API is unreachable: {session.error.message}
      </div>
    );
  }
  const s = session.data!;

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-[248px] shrink-0 flex-col border-r border-line bg-[#fbfaf8] px-3 py-5 lg:flex">
        <Brand />
        <nav className="mt-7 flex-1 space-y-6 overflow-y-auto" aria-label="Main">
          {NAV.map((g) => (
            <div key={g.group}>
              <p className="mb-1.5 px-2.5 text-[11px] font-medium uppercase tracking-[0.1em] text-faint">{g.group}</p>
              <ul className="space-y-0.5">
                {g.items.map((item) => {
                  const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
                  const Icon = item.icon;
                  return (
                    <li key={item.href}>
                      <Link
                        href={item.href}
                        aria-current={active ? "page" : undefined}
                        className={cn(
                          "group relative flex items-center gap-2.5 rounded-lg px-2.5 py-[7px] text-[13.5px] transition-colors",
                          active ? "bg-surface font-medium text-ink shadow-card ring-1 ring-line" : "text-ink-2 hover:bg-black/[0.035]",
                        )}
                      >
                        {active && <span className="absolute -left-3 top-1/2 h-4 w-[3px] -translate-y-1/2 rounded-r bg-amber-500" />}
                        <Icon className={cn("size-[16px]", active ? "text-amber-600" : "text-muted group-hover:text-ink-2")} strokeWidth={1.8} />
                        {item.label}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </nav>
        <Menu.Root>
          <Menu.Trigger className="mt-4 flex w-full items-center gap-2.5 rounded-xl border border-line bg-surface px-2.5 py-2 text-left shadow-card hover:border-line-strong">
            <div className="grid size-8 place-items-center rounded-full bg-amber-50 text-[12px] font-semibold text-amber-700">
              {s.user.full_name.split(" ").map((p) => p[0]).slice(0, 2).join("").toUpperCase()}
            </div>
            <div className="min-w-0 flex-1 leading-tight">
              <p className="truncate text-[13px] font-medium text-ink">{s.user.full_name}</p>
              <p className="truncate text-[11px] text-muted">{s.workspace.name} · {humanize(s.role)}</p>
            </div>
            <ChevronsUpDown className="size-3.5 text-muted" />
          </Menu.Trigger>
          <Menu.Portal>
            <Menu.Content side="top" align="start" sideOffset={6} className="z-50 w-[224px] rounded-xl border border-line bg-surface p-1 shadow-pop">
              <div className="px-2.5 py-2 text-[12px] text-muted">{s.user.email}</div>
              <Menu.Separator className="my-1 h-px bg-line" />
              <Menu.Item onSelect={signOut} className="flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-2 text-[13px] text-ink outline-none data-[highlighted]:bg-canvas">
                <LogOut className="size-3.5" /> Sign out
              </Menu.Item>
            </Menu.Content>
          </Menu.Portal>
        </Menu.Root>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="flex items-center justify-between border-b border-line bg-surface px-5 py-3 lg:hidden">
          <Brand />
        </header>
        <main className="mx-auto w-full max-w-[1240px] px-6 py-10 lg:px-10">{children}</main>
      </div>
    </div>
  );
}
