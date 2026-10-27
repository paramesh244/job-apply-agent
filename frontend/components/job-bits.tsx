import type { JobItem } from "@/lib/types";
import { cn } from "@/lib/utils";

export const PLATFORM_LABEL: Record<string, string> = {
  linkedin: "LinkedIn",
  naukri: "Naukri",
  indeed: "Indeed",
  foundit: "Foundit",
  instahyre: "Instahyre",
  wellfound: "Wellfound",
  career_sites: "Career site",
};

export function ageLabel(h: number | null) {
  if (h == null) return null;
  if (h < 1) return "under 1 h ago";
  if (h < 48) return `${Math.floor(h)} h ago`;
  return `${Math.floor(h / 24)} days ago`;
}

export function applicantsLabel(j: Pick<JobItem, "applicants_text" | "platform">) {
  if (j.applicants_text) return j.applicants_text;
  return j.platform === "indeed" ? "Indeed doesn't show applicants" : "Applicants not checked yet";
}

/** Green for strong matches, navy for other matches, grey below your threshold. */
export function ScorePill({ score, matched, className }: { score: number | null; matched?: boolean; className?: string }) {
  if (score == null) return <span className={cn("w-11 text-center text-sm text-muted", className)}>—</span>;
  const tone = matched && score >= 80 ? "bg-ok text-white" : matched ? "bg-navy text-white" : "bg-line text-ink";
  return (
    <span className={cn("inline-flex h-8 w-11 items-center justify-center rounded font-semibold tabular-nums", tone, className)}>
      {Math.round(score)}
    </span>
  );
}
