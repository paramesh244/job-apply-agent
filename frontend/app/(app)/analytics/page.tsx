import { EmptyState, PageHeader } from "@/components/ui/misc";

export const metadata = { title: "Analytics" };

export default function AnalyticsPage() {
  return (
    <>
      <PageHeader title="Analytics" description="What's working: response rates by platform, role, score and how early you applied." />
      <EmptyState title="Not enough data yet">
        Charts appear after your first applications. The most useful one compares response rate against the
        number of applicants when you applied, so you can tune your applicant limit.
      </EmptyState>
    </>
  );
}
