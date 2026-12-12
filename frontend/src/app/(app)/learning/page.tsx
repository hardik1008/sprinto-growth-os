import { FlaskConical } from "lucide-react";
import { StagePage } from "@/components/features/stage-page";

export default function Page() {
  return (
    <StagePage eyebrow="Agent 16" title="Learning Lab" icon={<FlaskConical />} emptyTitle="No edits to learn from yet"
      description="Patterns in how you edit drafts, turned into reviewed, versioned and reversible writing rules."
      requires={[
        "A rule is proposed only after the same kind of edit recurs in at least three independent drafts",
        "You approve every rule; each is versioned and can be rolled back",
        "No automatic model fine-tuning",
      ]}>
      Learning starts once you have reviewed and edited drafts in the Review Studio.
    </StagePage>
  );
}
