"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ExternalLink } from "lucide-react";
import Link from "next/link";
import { use, useState, type ReactNode } from "react";

import { ActivityFeed } from "@/components/activity-feed";
import { ageLabel, applicantsLabel, PLATFORM_LABEL, ScorePill } from "@/components/job-bits";
import { TailoredResume } from "@/components/tailored-resume";
import { ErrorText } from "@/components/ui/form";
import { Badge, EmptyState, Spinner } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import type { JobDetail, ScorePart } from "@/lib/types";
import { cn } from "@/lib/utils";

const STATUS: Record<string, { label: string; tone: "ok" | "neutral" | "amber" | "navy" }> = {
  matched: { label: "Matched", tone: "ok" },
  skipped: { label: "Below threshold", tone: "neutral" },
  filtered_out: { label: "Filtered out", tone: "amber" },
  discovered: { label: "Checking", tone: "navy" },
  needs_attention: { label: "Needs attention", tone: "amber" },
};
const PARTS = [
  ["skills", "Skills"],
  ["title", "Title"],
  ["experience", "Experience"],
  ["location", "Location"],
  ["salary", "Salary"],
] as const;

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="text-sm">{children}</dd>
    </div>
  );
}

function money(j: JobDetail) {
  if (!j.salary_min && !j.salary_max) return "Not listed";
  const range = [j.salary_min, j.salary_max].filter(Boolean).map((v) => v!.toLocaleString()).join(" – ");
  return `${range}${j.salary_currency ? ` ${j.salary_currency}` : ""} a year`;
}

function SkillChips({ skills, yours, label }: { skills: string[]; yours: Set<string>; label: string }) {
  if (!skills.length) return null;
  return (
    <div>
      <p className="mb-1.5 text-xs font-medium text-muted">{label}</p>
      <ul className="flex flex-wrap gap-1.5">
        {skills.map((s) => (
          <li
            key={s}
            className={cn(
              "rounded-sm px-1.5 py-0.5 text-xs font-medium",
              yours.has(s) ? "bg-ok-soft text-ok" : "border border-dashed border-line text-muted",
            )}
            title={yours.has(s) ? "You have this" : "Not in your profile"}
          >
            {s}
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function JobDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [fullDesc, setFullDesc] = useState(false);
  const job = useQuery({
    queryKey: ["job", id],
    queryFn: () =>
      api<JobDetail>(`/jobs/${id}`).catch((e) => {
        if (e instanceof ApiError && (e.status === 404 || e.status === 422)) return null;
        throw e;
      }),
  });

  if (job.isLoading) return <Spinner />;
  if (job.error) return <ErrorText>{job.error.message}</ErrorText>;
  const j = job.data;
  if (!j) {
    return (
      <EmptyState
        title="This job isn't available"
        action={
          <Link href="/jobs" className="text-sm font-medium text-navy hover:underline">
            Back to jobs
          </Link>
        }
      >
        It may have been found under a different account, or the link is wrong.
      </EmptyState>
    );
  }

  const status = STATUS[j.status] ?? { label: j.status, tone: "neutral" as const };
  const yours = new Set(j.your_skills);
  const meta = j.score_breakdown._meta as { threshold?: number } | undefined;
  const exp =
    j.experience_min != null ? `${j.experience_min}${j.experience_max != null ? `–${j.experience_max}` : "+"} years` : "Not stated";
  const desc = j.description ?? "";
  const longDesc = desc.length > 1600;

  return (
    <>
      <Link href="/jobs" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted hover:text-ink">
        <ArrowLeft className="h-3.5 w-3.5" aria-hidden /> All jobs
      </Link>

      <header className="mb-6 flex flex-wrap items-start gap-4">
        <ScorePill score={j.score} matched={j.status === "matched"} className="h-12 w-14 text-lg" />
        <div className="min-w-0 flex-1">
          <h1 className="text-2xl font-bold tracking-tight">{j.title}</h1>
          <p className="text-base text-muted">
            {[j.company, j.location, j.work_mode && j.work_mode[0]!.toUpperCase() + j.work_mode.slice(1)].filter(Boolean).join(" · ")}
          </p>
          <p className="mt-2 flex flex-wrap items-center gap-2 text-sm">
            <Badge tone={status.tone}>{status.label}</Badge>
            {j.search_profile && <span className="text-muted">from search profile &ldquo;{j.search_profile}&rdquo;</span>}
          </p>
        </div>
        <a
          href={j.url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex h-9 items-center gap-2 rounded bg-navy px-4 text-sm font-medium text-white hover:bg-[#173b6d]"
        >
          Open on {PLATFORM_LABEL[j.platform] ?? j.platform} <ExternalLink className="h-3.5 w-3.5" aria-hidden />
        </a>
      </header>

      {j.filter_reason && (
        <p className="mb-6 rounded-lg border border-amber/30 bg-amber-soft px-5 py-3 text-sm">
          <span className="font-semibold">Filtered out: </span>
          {j.filter_reason}
        </p>
      )}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="flex flex-col gap-6">
          {j.score != null && (
            <section className="rounded-lg border border-line bg-surface p-5">
              <h2 className="mb-1 text-base font-semibold">
                Score {Math.round(j.score)}/100
                {meta?.threshold != null && <span className="font-normal text-muted"> · your threshold is {meta.threshold}</span>}
              </h2>
              <ul className="mt-3 flex flex-col gap-3">
                {PARTS.map(([key, label]) => {
                  const p = j.score_breakdown[key] as ScorePart | undefined;
                  if (!p || !p.max) return null;
                  const pct = Math.round((p.points / p.max) * 100);
                  return (
                    <li key={key}>
                      <div className="flex items-baseline justify-between gap-3 text-sm">
                        <span className="font-medium">{label}</span>
                        <span className="tabular-nums text-muted">
                          {p.points}/{p.max}
                        </span>
                      </div>
                      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-line" aria-hidden>
                        <div className={cn("h-full rounded-full", pct >= 70 ? "bg-ok" : pct >= 40 ? "bg-navy" : "bg-amber")} style={{ width: `${pct}%` }} />
                      </div>
                      <p className="mt-1 text-xs text-muted">{p.note}</p>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          {j.status !== "filtered_out" && j.status !== "discovered" && <TailoredResume jobId={j.id} />}

          {(j.required_skills.length > 0 || j.nice_skills.length > 0) && (
            <section className="flex flex-col gap-3 rounded-lg border border-line bg-surface p-5">
              <h2 className="text-base font-semibold">Skills in the description</h2>
              <SkillChips label="Required" skills={j.required_skills} yours={yours} />
              <SkillChips label="Nice to have" skills={j.nice_skills} yours={yours} />
              <p className="text-xs text-muted">Green: in your profile. Dashed: not in your profile.</p>
            </section>
          )}

          <section className="rounded-lg border border-line bg-surface p-5">
            <h2 className="mb-3 text-base font-semibold">Description</h2>
            {desc ? (
              <>
                <div className={cn("whitespace-pre-line text-sm leading-relaxed", longDesc && !fullDesc && "max-h-96 overflow-hidden")}>
                  {desc}
                </div>
                {longDesc && (
                  <button onClick={() => setFullDesc((v) => !v)} className="mt-2 text-sm font-medium text-navy hover:underline">
                    {fullDesc ? "Show less" : "Show the full description"}
                  </button>
                )}
              </>
            ) : (
              <p className="text-sm text-muted">Not fetched yet. Open the original post to read it.</p>
            )}
          </section>
        </div>

        <aside className="flex flex-col gap-6">
          <dl className="grid grid-cols-2 gap-4 rounded-lg border border-line bg-surface p-5 lg:grid-cols-1">
            <Fact label="Posted">{ageLabel(j.age_hours) ?? j.posted_text ?? "Unknown"}</Fact>
            <Fact label="Applicants">{applicantsLabel(j)}</Fact>
            <Fact label="Experience asked">{exp}</Fact>
            <Fact label="Salary">{money(j)}</Fact>
            {j.employment_type && <Fact label="Type">{j.employment_type}</Fact>}
          </dl>

          <section className="rounded-lg border border-line bg-surface p-5">
            <h2 className="mb-2 text-base font-semibold">Posted on</h2>
            <ul className="flex flex-col gap-2 text-sm">
              {j.postings.map((p) => (
                <li key={p.url} className="flex items-center justify-between gap-3">
                  <a href={p.url} target="_blank" rel="noopener noreferrer" className="flex items-center gap-1.5 font-medium text-navy hover:underline">
                    {PLATFORM_LABEL[p.platform] ?? p.platform} <ExternalLink className="h-3 w-3" aria-hidden />
                  </a>
                  <span className="text-xs text-muted">{p.applicants_text ?? p.posted_text}</span>
                </li>
              ))}
            </ul>
          </section>

          {j.timeline.length > 0 && (
            <section>
              <h2 className="mb-2 text-base font-semibold">Timeline</h2>
              <ActivityFeed events={j.timeline} compact />
            </section>
          )}
        </aside>
      </div>
    </>
  );
}
