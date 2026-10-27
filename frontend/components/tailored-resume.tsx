"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Download, RefreshCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { ChosenResumePanel } from "@/components/role-resume";
import { Button } from "@/components/ui/button";
import { ErrorText } from "@/components/ui/form";
import { Badge, Spinner } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import type { DiffOp, JobResume, ResumeDiff, ResumeVersion, ValidationCounts, ValidationReport, ValidationStatus } from "@/lib/types";
import { cn, timeAgo } from "@/lib/utils";

export const RESUME_STATUS: Record<ValidationStatus, { label: string; tone: "ok" | "amber" | "bad" }> = {
  passed: { label: "Checked", tone: "ok" },
  fixed: { label: "Checked, with fixes", tone: "amber" },
  failed: { label: "Failed its check", tone: "bad" },
};

const SECTION_LABEL: Record<string, string> = {
  summary: "Summary",
  skills: "Skills",
  experience: "Experience",
  projects: "Projects",
  education: "Education",
  certifications: "Certifications",
};

const plural = (n: number, noun: string) => `${n} ${noun}${n === 1 ? "" : "s"}`;

/** "6 bullets: 2 reworded, 2 put back in your words, 1 dropped. 1 skill removed." */
export function countsLine(c: Partial<ValidationCounts>) {
  if (!c.bullets) return "";
  const parts = [`${c.rewritten ?? 0} reworded`];
  if (c.reverted) parts.push(`${c.reverted} put back in your words`);
  if (c.dropped) parts.push(`${c.dropped} dropped`);
  let line = `${plural(c.bullets, "bullet")}: ${parts.join(", ")}.`;
  if (c.skills_removed) line += ` ${plural(c.skills_removed, "skill")} removed.`;
  return line;
}

export function ResumeDownload({ id, format, size = "sm" }: { id: string; format: "pdf" | "docx"; size?: "sm" | "md" }) {
  const [error, setError] = useState<string>();
  const download = useMutation({
    mutationFn: () => api<{ url: string }>(`/resumes/${id}/download?format=${format}`),
    // Served as an attachment, so this downloads without leaving the page.
    onSuccess: ({ url }) => {
      setError(undefined);
      window.location.assign(url);
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : "Download failed. Try again."),
  });
  return (
    <span className="inline-flex flex-col gap-1">
      <Button variant="secondary" size={size} onClick={() => download.mutate()} disabled={download.isPending}>
        {download.isPending ? <Spinner className="h-3.5 w-3.5" /> : <Download className="h-3.5 w-3.5" aria-hidden />}
        {format.toUpperCase()}
      </Button>
      {error && <ErrorText>{error}</ErrorText>}
    </span>
  );
}

function Ops({ ops }: { ops: DiffOp[] }) {
  return (
    <>
      {ops.map(([op, text], i) =>
        op === "delete" ? (
          <del key={i} className="rounded-sm bg-bad-soft text-bad">
            {text}
          </del>
        ) : op === "insert" ? (
          <ins key={i} className="rounded-sm bg-ok-soft text-ok no-underline">
            {text}
          </ins>
        ) : (
          <span key={i}>{text}</span>
        ),
      )}
    </>
  );
}

function Preview({ id }: { id: string }) {
  const html = useQuery({ queryKey: ["resume-html", id], queryFn: () => api<{ html: string }>(`/resumes/${id}/html`), staleTime: Infinity });
  if (html.isLoading) return <Spinner />;
  if (html.error) return <ErrorText>{html.error.message}</ErrorText>;
  return (
    <>
      <iframe
        title="Tailored resume preview"
        sandbox=""
        srcDoc={html.data?.html}
        className="h-[960px] w-full rounded border border-line bg-white"
      />
      <p className="mt-2 text-xs text-muted">The PDF is printed from this page on A4.</p>
    </>
  );
}

function Changes({ diff }: { diff: ResumeDiff }) {
  const orderChanged = diff.sections.tailored.join() !== diff.sections.master.filter((s) => diff.sections.tailored.includes(s)).join();
  return (
    <div className="flex flex-col gap-5 text-sm">
      <p className="text-xs text-muted">
        <ins className="rounded-sm bg-ok-soft text-ok no-underline">Added wording</ins> and{" "}
        <del className="rounded-sm bg-bad-soft text-bad">removed wording</del>, compared with the bullets each line came from.
      </p>
      {orderChanged && (
        <p>
          <span className="font-medium">Section order: </span>
          {diff.sections.tailored.map((s) => SECTION_LABEL[s] ?? s).join(" → ")}
        </p>
      )}
      {diff.summary && diff.summary.status !== "original" && (
        <div>
          <h3 className="mb-1 font-semibold">Summary</h3>
          <p className="leading-relaxed">
            {diff.summary.status === "left_out" ? <span className="text-muted">Left out. </span> : null}
            {diff.summary.status === "reverted" ? <span className="text-muted">Kept in your words. </span> : null}
            <Ops ops={diff.summary.ops} />
          </p>
        </div>
      )}
      {diff.items.map((item) => {
        const bullets = diff.bullets.filter((b) => b.item_id === item.id);
        return (
          <div key={item.id}>
            <h3 className="flex flex-wrap items-center gap-2 font-semibold">
              {item.label}
              {item.change === "left_out" && <Badge>Left out</Badge>}
              {item.change === "moved" && <Badge tone="navy">Moved</Badge>}
              {item.reordered && <Badge tone="navy">Bullets reordered</Badge>}
            </h3>
            {bullets.length > 0 && (
              <ul className="mt-1.5 flex list-disc flex-col gap-1.5 pl-5 leading-relaxed">
                {bullets.map((b, i) => (
                  <li key={i}>
                    <Ops ops={b.ops} />
                    {b.status === "reverted" && <span className="ml-1.5 text-xs text-amber">your words: the rewording failed a check</span>}
                    {b.status === "original" && <span className="ml-1.5 text-xs text-muted">unchanged</span>}
                  </li>
                ))}
              </ul>
            )}
            {item.bullets_left_out.length > 0 && (
              <div className="mt-1.5 text-muted">
                <p className="text-xs font-medium">Left out</p>
                <ul className="mt-0.5 flex list-disc flex-col gap-1 pl-5">
                  {item.bullets_left_out.map((t, i) => (
                    <li key={i}>{t}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        );
      })}
      <div>
        <h3 className="mb-1.5 font-semibold">Skills</h3>
        <ul className="flex flex-wrap gap-1.5">
          {diff.skills.kept.map((s) => (
            <li key={s} className="rounded-sm bg-line/60 px-1.5 py-0.5 text-xs font-medium">
              {s}
            </li>
          ))}
          {diff.skills.added_from_bullets.map((s) => (
            <li key={s} className="rounded-sm bg-ok-soft px-1.5 py-0.5 text-xs font-medium text-ok" title="Named in one of your bullets">
              {s}
            </li>
          ))}
          {diff.skills.left_out.map((s) => (
            <li key={s} className="rounded-sm border border-dashed border-line px-1.5 py-0.5 text-xs text-muted line-through" title="Left out for this job">
              {s}
            </li>
          ))}
        </ul>
        {diff.skills.added_from_bullets.length > 0 && (
          <p className="mt-1.5 text-xs text-muted">Green: named in your bullets but not in your skills list. Struck through: left out for this job.</p>
        )}
      </div>
    </div>
  );
}

function Checks({ report }: { report: ValidationReport }) {
  const offline = report.method === "offline";
  return (
    <div className="flex flex-col gap-4 text-sm">
      <p className="leading-relaxed">
        {report.status === "failed"
          ? "The final check found a problem, so this resume won't be used until it's fixed. Make it again, or edit your master profile."
          : offline
            ? "Nothing was reworded: every bullet is in your own words, chosen and ordered for this job."
            : report.status === "fixed"
              ? "Some rewordings said more than your master profile, so they were put back in your own words or dropped. What's left was checked; read it through before it's sent."
              : "Every reworded claim was checked against your master profile: numbers, names and skills by rule, then meaning by a second AI pass."}
      </p>
      {report.final_check.length > 0 && (
        <ul className="list-disc pl-5 text-bad">
          {report.final_check.map((p, i) => (
            <li key={i}>{p}</li>
          ))}
        </ul>
      )}
      {report.notes.length > 0 && (
        <ul className="flex flex-col gap-1 text-muted">
          {report.notes.map((n, i) => (
            <li key={i}>{n}</li>
          ))}
        </ul>
      )}
      {report.issues.length > 0 && (
        <ul className="divide-y divide-line rounded-lg border border-line">
          {report.issues.map((issue, i) => (
            <li key={i} className="flex flex-col gap-1.5 px-4 py-3">
              <p className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{issue.where}</span>
                <Badge tone={issue.action === "reverted" ? "amber" : "neutral"}>
                  {issue.action === "reverted" ? "Put back in your words" : issue.action === "dropped" ? "Dropped" : "Removed"}
                </Badge>
              </p>
              <p className="text-muted">
                <span className="text-xs font-medium">Proposed: </span>
                {issue.proposed}
              </p>
              <ul className="list-disc pl-5">
                {issue.problems.map((p, j) => (
                  <li key={j}>{p}</li>
                ))}
              </ul>
              {issue.replacement.length > 0 && (
                <p>
                  <span className="text-xs font-medium text-muted">Now: </span>
                  {issue.replacement.join(" / ")}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const TABS = [
  { id: "preview", label: "Preview" },
  { id: "changes", label: "Changes" },
  { id: "checks", label: "Checks" },
] as const;

function Version({ resume }: { resume: ResumeVersion }) {
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("preview");
  const report = resume.validation_report;
  return (
    <>
      {resume.plan.focus && <p className="mt-3 text-sm">{resume.plan.focus}</p>}
      {resume.plan.method === "ai" && <p className="mt-1 text-sm text-muted">{countsLine(report.counts)}</p>}
      <div role="tablist" aria-label="Tailored resume" className="mb-4 mt-4 flex flex-wrap gap-1.5">
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={cn(
              "rounded border px-3 py-1.5 text-sm font-medium",
              tab === t.id ? "border-navy bg-navy-soft text-navy" : "border-line bg-surface text-muted hover:text-ink",
            )}
          >
            {t.label}
            {t.id === "checks" && report.issues.length > 0 && <span className="tabular-nums"> {report.issues.length}</span>}
          </button>
        ))}
      </div>
      <div role="tabpanel">
        {tab === "preview" && <Preview id={resume.id} />}
        {tab === "changes" && <Changes diff={resume.diff} />}
        {tab === "checks" && <Checks report={report} />}
      </div>
    </>
  );
}

/** The job's tailored resume: status, files, and what changed from the master profile. */
export function TailoredResume({ jobId }: { jobId: string }) {
  const qc = useQueryClient();
  const state = useQuery({
    queryKey: ["job-resume", jobId],
    queryFn: () => api<JobResume>(`/jobs/${jobId}/resume`),
    refetchInterval: (q) => (q.state.data?.pending ? 3000 : false),
  });
  const make = useMutation({
    mutationFn: () => api<JobResume>(`/jobs/${jobId}/resume`, { method: "POST" }),
    onSuccess: (d) => qc.setQueryData(["job-resume", jobId], d),
  });

  // When tailoring finishes, refresh the job's timeline and the lists that show resume status.
  const wasPending = useRef(false);
  const pending = state.data?.pending ?? false;
  useEffect(() => {
    if (wasPending.current && !pending) {
      qc.invalidateQueries({ queryKey: ["job", jobId] });
      qc.invalidateQueries({ queryKey: ["jobs"] });
      qc.invalidateQueries({ queryKey: ["tailored"] });
      qc.invalidateQueries({ queryKey: ["usage"] });
    }
    wasPending.current = pending;
  }, [pending, jobId, qc]);

  if (state.isLoading) return null;
  if (state.error) return <ErrorText>{state.error.message}</ErrorText>;
  const s = state.data!;
  if (!s.tailoring && s.chosen) return <ChosenResumePanel chosen={s.chosen} />;
  const resume = s.resume;
  const status = resume ? RESUME_STATUS[resume.validation_status] : null;

  return (
    <section className="rounded-lg border border-line bg-surface p-5" aria-busy={s.pending}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">Tailored resume</h2>
          {resume && status && (
            <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-muted">
              <Badge tone={status.tone}>{status.label}</Badge>
              <span>
                Made {timeAgo(resume.created_at)}
                {resume.plan.method === "offline" ? " without AI" : ""}
                {resume.master_version != null ? ` from master profile v${resume.master_version}` : ""}
              </span>
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-start gap-2">
          {resume && <ResumeDownload id={resume.id} format="pdf" />}
          {resume && <ResumeDownload id={resume.id} format="docx" />}
          {s.can_generate && (
            <Button
              variant={resume ? "ghost" : "primary"}
              size="sm"
              onClick={() => make.mutate()}
              disabled={make.isPending || s.pending}
              title={resume ? "Make a new version; this one is kept" : undefined}
            >
              <RefreshCw className={cn("h-3.5 w-3.5", s.pending && "animate-spin")} aria-hidden />
              {resume ? "Make again" : "Make one now"}
            </Button>
          )}
        </div>
      </div>

      {make.error && <div className="mt-3"><ErrorText>{make.error.message}</ErrorText></div>}
      {s.pending && (
        <p role="status" className="mt-3 flex items-center gap-2 text-sm text-navy">
          <Spinner className="h-3.5 w-3.5" />
          Tailoring your resume. This usually takes under a minute.
        </p>
      )}
      {s.pending && !s.worker_online && (
        <p className="mt-2 flex gap-2 text-sm">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber" aria-hidden />
          The worker isn&apos;t running, so this will wait until it starts. <code className="rounded-sm bg-paper px-1">./run.sh</code> starts it.
        </p>
      )}
      {s.error && !s.pending && <div className="mt-3"><ErrorText>The last attempt failed: {s.error}</ErrorText></div>}
      {!resume && !s.pending && (
        <p className="mt-2 text-sm text-muted">
          {s.can_generate
            ? "Not made yet. The agent makes one for every match: it rewords and reorders your master profile for this job, never adding to it, and checks every claim."
            : s.reason}
        </p>
      )}
      {resume && <Version key={resume.id} resume={resume} />}
    </section>
  );
}
