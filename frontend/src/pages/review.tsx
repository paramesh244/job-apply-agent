import { EmptyState, PageHeader } from "@/components/ui/misc";
import { useTitle } from "@/lib/hooks";

export default function ReviewPage() {
  useTitle("Review queue");
  return (
    <>
      <PageHeader
        title="Review queue"
        description="Applications waiting for your approval, with the tailored resume and answers ready to check."
      />
      <EmptyState title="Nothing to review">
        In Review mode, which is the default, every application stops here before it&apos;s submitted. You can edit the
        resume or answers, then approve or reject it. Approving re-checks that the job is still under 24 hours old
        and under your applicant limit.
      </EmptyState>
    </>
  );
}
