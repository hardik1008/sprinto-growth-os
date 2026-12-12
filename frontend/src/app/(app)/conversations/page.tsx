import { Inbox } from "lucide-react";
import { StagePage } from "@/components/features/stage-page";

export default function Page() {
  return (
    <StagePage eyebrow="Agent 12" title="Conversations" icon={<Inbox />} emptyTitle="No conversations"
      description="Email threads with prospects, each reply classified with a confidence level and a recommended next action."
      requires={[
        "Requires a connected Gmail account",
        "Opt-outs and bounces are acted on immediately and added to the suppression list",
        "Ambiguous or low-confidence replies go to a human",
      ]}>
      Threads appear after approved emails have been sent from a connected mailbox.
    </StagePage>
  );
}
