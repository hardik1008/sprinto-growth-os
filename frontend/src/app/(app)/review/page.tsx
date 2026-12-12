import { FileCheck2 } from "lucide-react";
import { StagePage } from "@/components/features/stage-page";

export default function Page() {
  return (
    <StagePage eyebrow="Agents 9 & 10" title="Review Studio" icon={<FileCheck2 />} emptyTitle="Nothing awaiting your review"
      description="Every first-touch email, with its research, scores, evidence and quality breakdown. Nothing is sent without your approval."
      requires={[
        "Approve, edit and approve, reject, regenerate or change recipient",
        "Approval is bound to the exact draft version — any edit invalidates it",
        "Hard failures (unsupported claims, wrong person, fake personalisation) block approval",
      ]}>
      Drafts appear here once a qualified company has a verified decision-maker and your approved Sprinto product claims are configured.
    </StagePage>
  );
}
