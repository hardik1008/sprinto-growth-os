"use client";

import type { ReactNode } from "react";
import { Lock } from "lucide-react";
import { PageHeader } from "@/components/ui/page-header";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/states";

/** A pipeline stage whose agents are not enabled yet. Shows a truthful empty state — no sample records. */
export function StagePage({ eyebrow, title, description, icon, emptyTitle, children, requires }: {
  eyebrow: string; title: string; description: string; icon: ReactNode; emptyTitle: string; children: ReactNode;
  requires: string[];
}) {
  return (
    <>
      <PageHeader eyebrow={eyebrow} title={title} description={description} />
      <Card>
        <EmptyState
          icon={icon}
          title={emptyTitle}
          note={
            <span className="inline-flex items-center gap-1.5"><Lock className="size-3" />This stage is not enabled in the current release, so nothing has been generated.</span>
          }
        >
          {children}
          <ul className="mx-auto mt-5 max-w-sm space-y-1.5 text-left text-[13px] text-ink-2">
            {requires.map((r) => (
              <li key={r} className="flex gap-2"><span className="mt-[7px] size-1.5 shrink-0 rounded-full bg-amber-500" />{r}</li>
            ))}
          </ul>
        </EmptyState>
      </Card>
    </>
  );
}
