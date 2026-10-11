"use client";

import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowRight, ExternalLink, Search, Square } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { ErrorText, Input } from "@/components/ui/form";
import { ageLabel, applicantsLabel, PLATFORM_LABEL, ScorePill } from "@/components/job-bits";
import { RESUME_STATUS } from "@/components/tailored-resume";
import { Badge, EmptyState, PageHeader, Spinner } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { useAgent, useAgentAction } from "@/lib/hooks";
import type { Agent, JobItem, JobsResponse, JobStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

const TABS: { id: JobStatus | "all"; label: string; empty: string }[] = [
  { id: "matched", label: "Matched", empty: "No matches yet. Jobs that pass every filter and score above your threshold appear here." },
  { id: "discovered", label: "Checking", empty: "Nothing waiting. New jobs sit here briefly while the agent opens their page." },
  { id: "skipped", label: "Below threshold", empty: "No jobs scored below your threshold." },
  { id: "filtered_out", label: "Filtered out", empty: "Nothing filtered out yet." },
  { id: "needs_attention", label: "Needs attention", empty: "Nothing needs your attention." },
  { id: "all", label: "All", empty: "No jobs yet." },
];
const PAGE = 50;

function Row({ j }: { j: JobItem }) {
  return (
    <li className="flex items-start gap-4 px-4 py-3.5">
      <ScorePill score={j.score} matched={j.status === "matched"} className="mt-0.5 shrink-0" />
      <div className="min-w-0 flex-1">
        <Link href={`/jobs/${j.id}`} className="font-semibold hover:text-navy hover:underline">
          {j.title}
        </Link>
        <p className="text-sm text-muted">
          {[j.company, j.location, j.work_mode && j.work_mode[0]!.toUpperCase() + j.work_mode.slice(1)].filter(Boolean).join(" · ")}
        </p>
        {j.filter_reason && <p className="mt-1 text-sm text-ink">{j.filter_reason}</p>}
        {j.resume_status && (
          <p className="mt-1 text-xs text-muted">
            Tailored resume: <Badge tone={RESUME_STATUS[j.resume_status].tone}>{RESUME_STATUS[j.resume_status].label}</Badge>
          </p>
        )}
      </div>
      <div className="hidden shrink-0 flex-col items-end gap-1 text-right text-sm text-muted sm:flex">
        <span className="flex items-center gap-2">
          <Badge>{PLATFORM_LABEL[j.platform] ?? j.platform}</Badge>
          {ageLabel(j.age_hours) ?? j.posted_text}
        </span>
        <span>{applicantsLabel(j)}</span>
      </div>
      <a
        href={j.url}
        target="_blank"
        rel="noopener noreferrer"
        aria-label={`Open ${j.title} on ${PLATFORM_LABEL[j.platform] ?? j.platform}`}
        className="mt-1 shrink-0 text-muted hover:text-navy"
      >
        <ExternalLink className="h-4 w-4" />
      </a>
    </li>
  );
}

/** What "Find jobs" is doing, or why it can't run. */
function SearchStatus({
  agent,
  searching,
  finished,
  stopped,
  error,
}: {
  agent?: Agent;
  searching: boolean;
  finished: boolean;
  stopped: boolean;
  error?: string;
}) {
  if (!agent) return null;
  if (agent.problems.length) {
    return (
      <div className="mb-4 rounded-lg border border-amber/30 bg-amber-soft px-5 py-4 text-sm">
        <p className="font-semibold">Before you can find jobs</p>
        <ul className="mt-2 flex flex-col gap-1.5">
          {agent.problems.map((p) => (
            <li key={p.key}>
              <Link href={p.href} className="inline-flex items-center gap-1.5 font-medium text-navy hover:underline">
                {p.message} <ArrowRight className="h-3.5 w-3.5" aria-hidden />
              </Link>
            </li>
          ))}
        </ul>
      </div>
    );
  }
  if (!agent.worker_online) {
    return (
      <p role="status" className="mb-4 flex gap-2.5 rounded-lg border border-amber/30 bg-amber-soft px-5 py-3 text-sm">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber" aria-hidden />
        <span>
          <strong>The background worker isn&apos;t running</strong>, so searches won&apos;t start. Restart{" "}
          <code className="rounded-sm bg-surface px-1">./run.sh</code>, which starts it.
        </span>
      </p>
    );
  }
  if (error) return <div className="mb-4"><ErrorText>{error}</ErrorText></div>;
  if (searching) {
    const left = agent.queue.queued + agent.queue.running;
    return (
      <p role="status" className="mb-4 flex items-center gap-2.5 rounded-lg border border-navy/25 bg-navy-soft px-5 py-3 text-sm text-navy">
        <Spinner className="h-3.5 w-3.5 shrink-0" />
        <span>
          {agent.current_action ?? "Starting the search"}
          <span className="text-muted"> · {left} step{left === 1 ? "" : "s"} left. Jobs appear below as they&apos;re checked.</span>
        </span>
      </p>
    );
  }
  if (stopped) {
    return (
      <p role="status" className="mb-4 rounded-lg border border-line bg-surface px-5 py-3 text-sm">
        Search stopped. Jobs it had already found stay below; any it hadn&apos;t checked yet are checked the next time you
        search.
      </p>
    );
  }
  if (finished) {
    return (
      <p role="status" className="mb-4 rounded-lg border border-ok/30 bg-ok-soft px-5 py-3 text-sm">
        Search finished. The <strong>All</strong> tab shows everything found, including filtered-out jobs and why. The{" "}
        <Link href="/agent" className="font-medium text-navy hover:underline">activity log</Link> has a summary per platform.
      </p>
    );
  }
  return null;
}

export default function JobsPage() {
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("matched");
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const { data: agent } = useAgent();
  const action = useAgentAction();
  const searching = !!agent && agent.queue.queued + agent.queue.running > 0;
  const busy = searching || agent?.state === "running";

  // "Find jobs" = one search on every switched-on platform now, even while the agent is stopped.
  const [started, setStarted] = useState(false);
  const [finished, setFinished] = useState(false);
  const [stopped, setStopped] = useState(false);
  const wasSearching = useRef(false);
  const qc = useQueryClient();
  useEffect(() => {
    if (wasSearching.current && !searching) {
      // Polling stops with the search, so fetch the final results once.
      qc.invalidateQueries({ queryKey: ["jobs"] });
      if (started && !stopped) setFinished(true);
    }
    wasSearching.current = searching;
  }, [searching, started, stopped, qc]);
  const findJobs = () => {
    setFinished(false);
    setStopped(false);
    action.mutate(
      { path: "/run-now" },
      {
        onSuccess: () => {
          setStarted(true);
          setTab("all");
          setLimit(PAGE);
        },
      },
    );
  };
  const canFind = !!agent && agent.problems.length === 0 && !searching && !action.isPending;
  const stopSearching = () =>
    action.mutate(
      { path: "/cancel" },
      {
        onSuccess: () => {
          setStopped(true);
          setFinished(false);
          qc.invalidateQueries({ queryKey: ["jobs"] });
        },
      },
    );

  const jobs = useQuery({
    queryKey: ["jobs", tab, q.trim(), limit],
    queryFn: () => api<JobsResponse>(`/jobs?${new URLSearchParams({ status: tab, q: q.trim(), limit: String(limit) })}`),
    placeholderData: keepPreviousData,
    refetchInterval: searching ? 4000 : busy ? 10_000 : false,
  });
  const counts = jobs.data?.counts ?? {};
  const total = Object.values(counts).reduce((a, b) => a + (b ?? 0), 0);
  const current = TABS.find((t) => t.id === tab)!;

  return (
    <>
      <PageHeader
        title="Jobs"
        description="Every job the agent finds, with its score, why it was filtered out, and a link to the original post."
        actions={
          <>
            {searching && (
              <Button variant="secondary" onClick={stopSearching} disabled={action.isPending}>
                <Square className="h-4 w-4" aria-hidden /> Stop searching
              </Button>
            )}
            <Button onClick={findJobs} disabled={!canFind} title="Search every switched-on platform once, now">
              {searching || action.isPending ? <Spinner className="border-white/40 border-t-white" /> : <Search className="h-4 w-4" aria-hidden />}
              {searching ? "Searching..." : "Find jobs"}
            </Button>
          </>
        }
      />
      <SearchStatus agent={agent} searching={searching} finished={finished} stopped={stopped} error={action.error?.message} />

      <div role="tablist" aria-label="Job status" className="mb-4 flex flex-wrap gap-1.5">
        {TABS.map((t) => {
          const n = t.id === "all" ? total : (counts[t.id] ?? 0);
          if (t.id === "needs_attention" && !n && tab !== t.id) return null;
          return (
            <button
              key={t.id}
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => {
                setTab(t.id);
                setLimit(PAGE);
              }}
              className={cn(
                "rounded border px-3 py-1.5 text-sm font-medium",
                tab === t.id ? "border-navy bg-navy-soft text-navy" : "border-line bg-surface text-muted hover:text-ink",
              )}
            >
              {t.label} <span className="tabular-nums">{n}</span>
            </button>
          );
        })}
        <Input
          aria-label="Search jobs"
          placeholder="Search title, company or city"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className="ml-auto w-full max-w-xs sm:w-64"
        />
      </div>

      {jobs.error && <ErrorText>{jobs.error.message}</ErrorText>}
      {!jobs.data ? (
        !jobs.error && <Spinner />
      ) : total === 0 ? (
        <EmptyState
          title="No jobs yet"
          action={
            <Button onClick={findJobs} disabled={!canFind}>
              <Search className="h-4 w-4" aria-hidden /> Find jobs
            </Button>
          }
        >
          Click Find jobs to search now, or start the agent to search every hour. It only keeps posts from the last 24 hours with at most 10 applicants by
          default; you can change both limits per search profile.
        </EmptyState>
      ) : jobs.data.items.length === 0 ? (
        <p className="rounded-lg border border-dashed border-line bg-surface px-5 py-8 text-sm text-muted">
          {q.trim() ? `Nothing matches "${q.trim()}" here.` : current.empty}
        </p>
      ) : (
        <>
          <ul className={cn("divide-y divide-line rounded-lg border border-line bg-surface", jobs.isFetching && "opacity-80")}>
            {jobs.data.items.map((j) => (
              <Row key={j.id} j={j} />
            ))}
          </ul>
          {jobs.data.total > jobs.data.items.length && (
            <button onClick={() => setLimit((l) => l + PAGE)} className="mt-3 text-sm font-medium text-navy hover:underline">
              Show more ({jobs.data.total - jobs.data.items.length} left)
            </button>
          )}
        </>
      )}
    </>
  );
}
