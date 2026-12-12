import { Users } from "lucide-react";
import { StagePage } from "@/components/features/stage-page";

export default function Page() {
  return (
    <StagePage eyebrow="Agents 6 & 7" title="Decision Makers" icon={<Users />} emptyTitle="No decision-makers identified"
      description="The people with real influence over a compliance purchase, why each was chosen, and the verification status of their email."
      requires={[
        "Only people found on a cited public source or returned by a connected provider",
        "Scored on problem ownership, authority, seniority, stage fit, current employment and identity confidence",
        "Email status shown as verified, risky, catch-all, unknown, invalid or suppressed — never overstated",
      ]}>
      Contacts are discovered after a company has been researched and qualified.
    </StagePage>
  );
}
