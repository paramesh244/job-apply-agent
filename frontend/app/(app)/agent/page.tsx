"use client";

import { AlertTriangle, ArrowRight, Pause, Play, Search, Square } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState, type FormEvent } from "react";

import { ActivityFeed } from "@/components/activity-feed";
import { Button } from "@/components/ui/button";
import { ErrorText, Field, Input, Select } from "@/components/ui/form";
import { Badge, PageHeader, Section, Spinner } from "@/components/ui/misc";
import { useAgent, useAgentAction, useEventFeed } from "@/lib/hooks";
import type { Agent, AgentSettings } from "@/lib/types";
import { cn, timeAgo } from "@/lib/utils";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const INTERVALS = [15, 30, 60, 120, 240, 480];

const STATE = {
  running: { label: "Running", dot: "bg-ok", text: "text-ok" },
  paused: { label: "Paused", dot: "bg-amber", text: "text-amber" },
  stopped: { label: "Stopped", dot: "bg-muted/50", text: "text-muted" },
} as const;

function every(min: number) {
  return min % 60 === 0 ? `${min / 60 === 1 ? "hour" : `${min / 60} hours`}` : `${min} min`;
}

function Status({ agent }: { agent: Agent }) {
  const action = useAgentAction();
  const s = STATE[agent.state];
  const blocked = agent.problems.length > 0;
  const busy = action.isPending;
  const run = (path: string) => action.mutate({ path });
  const q = agent.queue;

  return (
    <div className="rounded-lg border border-line bg-surface">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 px-5 py-4">
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-2 text-lg font-semibold">
            <span className={cn("h-2.5 w-2.5 rounded-full", s.dot, agent.state === "running" && "animate-pulse")} aria-hidden />
            <span className={s.text}>{s.label}</span>
            {agent.reason && <span className="text-sm font-normal text-muted">· {agent.reason}</span>}
          </p>
          <p className="mt-1 text-sm text-muted">
            {agent.searching.length
              ? `Searches ${agent.searching.join(", ")} every ${every(agent.discover_every_min)}, ${agent.window_start}–${agent.window_end} (${agent.timezone}).`
              : "No platform it can search is switched on yet."}
            {agent.last_search_at && ` Last search ${timeAgo(agent.last_search_at)}.`}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {busy && <Spinner />}
          {agent.state !== "running" && (
            <Button onClick={() => run("/start")} disabled={busy || blocked}>
              <Play className="h-4 w-4" aria-hidden /> {agent.state === "paused" ? "Resume" : "Start"}
            </Button>
          )}
          {agent.state === "running" && (
            <Button variant="secondary" onClick={() => run("/pause")} disabled={busy}>
              <Pause className="h-4 w-4" aria-hidden /> Pause
            </Button>
          )}
          {agent.state !== "stopped" && (
            <Button variant="secondary" onClick={() => run("/stop")} disabled={busy}>
              <Square className="h-4 w-4" aria-hidden /> Stop
            </Button>
          )}
          {q.queued + q.running > 0 ? (
            <Button variant="secondary" onClick={() => run("/cancel")} disabled={busy} title="Cancel the searches and checks in progress">
              <Square className="h-4 w-4" aria-hidden /> Stop searching
            </Button>
          ) : (
            <Button variant="secondary" onClick={() => run("/run-now")} disabled={busy || blocked} title="Search every profile and platform once, now">
              <Search className="h-4 w-4" aria-hidden /> Search now
            </Button>
          )}
        </div>
      </div>

      {agent.current_action && (
        <p className="flex items-center gap-2 border-t border-line bg-navy-soft px-5 py-2.5 text-sm text-navy">
          <Spinner className="h-3.5 w-3.5" /> {agent.current_action}
        </p>
      )}

      <dl className="grid grid-cols-2 gap-px border-t border-line bg-line text-sm sm:grid-cols-4">
        {[
          ["Waiting", q.queued],
          ["Running", q.running],
          ["Retrying", q.failed],
          ["Set aside", q.dead],
        ].map(([label, n]) => (
          <div key={label} className="bg-surface px-5 py-3">
            <dt className="text-xs text-muted">{label}</dt>
            <dd className={cn("text-lg font-semibold tabular-nums", label === "Set aside" && Number(n) > 0 && "text-bad")}>{n}</dd>
          </div>
        ))}
      </dl>
      {action.error && (
        <div className="border-t border-line px-5 py-3">
          <ErrorText>{action.error.message}</ErrorText>
        </div>
      )}
    </div>
  );
}

function Notices({ agent }: { agent: Agent }) {
  const notes: { tone: "amber" | "navy"; body: React.ReactNode }[] = [];
  if (!agent.worker_online) {
    notes.push({
      tone: "amber",
      body: (
        <>
          <strong>The background worker isn&apos;t running</strong>, so nothing will be searched. It starts with{" "}
          <code className="rounded-sm bg-surface px-1">./run.sh</code>; restart that if it&apos;s already open.
        </>
      ),
    });
  }
  if (agent.state === "running" && !agent.in_run_window && agent.problems.length === 0) {
    notes.push({
      tone: "navy",
      body: (
        <>
          Outside your run window, so the agent is waiting. Searches start again at {agent.window_start} ({agent.timezone}). Use{" "}
          <strong>Search now</strong> to search once anyway.
        </>
      ),
    });
  }
  if (!notes.length && !agent.problems.length) return null;
  return (
    <div className="mb-4 flex flex-col gap-3">
      {agent.problems.length > 0 && (
        <div className="rounded-lg border border-amber/30 bg-amber-soft px-5 py-4 text-sm">
          <p className="font-semibold">Before the agent can start</p>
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
      )}
      {notes.map((n, i) => (
        <p
          key={i}
          role="status"
          className={cn(
            "flex gap-2.5 rounded-lg border px-5 py-3 text-sm",
            n.tone === "amber" ? "border-amber/30 bg-amber-soft" : "border-navy/25 bg-navy-soft",
          )}
        >
          {n.tone === "amber" && <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber" aria-hidden />}
          <span>{n.body}</span>
        </p>
      ))}
    </div>
  );
}

function Schedule({ agent }: { agent: Agent }) {
  const action = useAgentAction();
  const initial = useMemo<AgentSettings>(
    () => ({
      discover_every_min: agent.discover_every_min,
      timezone: agent.timezone,
      window_start: agent.window_start,
      window_end: agent.window_end === "24:00" ? "23:59" : agent.window_end,
      window_days: agent.window_days,
    }),
    [agent.discover_every_min, agent.timezone, agent.window_start, agent.window_end, agent.window_days],
  );
  const [s, setS] = useState(initial);
  const [saved, setSaved] = useState(false);
  useEffect(() => setS(initial), [initial]);
  const dirty = JSON.stringify(s) !== JSON.stringify(initial);

  const save = (e: FormEvent) => {
    e.preventDefault();
    setSaved(false);
    action.mutate({ path: "/settings", body: s }, { onSuccess: () => setSaved(true) });
  };
  const toggleDay = (d: number) =>
    setS((x) => ({ ...x, window_days: x.window_days.includes(d) ? x.window_days.filter((v) => v !== d) : [...x.window_days, d].sort() }));

  return (
    <form onSubmit={save} className="grid gap-4 rounded-lg border border-line bg-surface p-5 sm:grid-cols-2 lg:grid-cols-4">
      <Field label="Search every" hint="Fresh jobs fill up fast; hourly is a good default.">
        {(id) => (
          <Select id={id} value={s.discover_every_min} onChange={(e) => setS({ ...s, discover_every_min: Number(e.target.value) })}>
            {INTERVALS.map((m) => (
              <option key={m} value={m}>
                {every(m)}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field label="From">
        {(id) => <Input id={id} type="time" value={s.window_start} onChange={(e) => setS({ ...s, window_start: e.target.value })} />}
      </Field>
      <Field label="Until">
        {(id) => <Input id={id} type="time" value={s.window_end} onChange={(e) => setS({ ...s, window_end: e.target.value })} />}
      </Field>
      <Field label="Time zone">
        {(id) => <Input id={id} value={s.timezone} onChange={(e) => setS({ ...s, timezone: e.target.value })} />}
      </Field>
      <fieldset className="sm:col-span-2 lg:col-span-4">
        <legend className="mb-1.5 text-sm font-medium">On these days</legend>
        <div className="flex flex-wrap gap-1.5">
          {DAYS.map((d, i) => (
            <button
              key={d}
              type="button"
              aria-pressed={s.window_days.includes(i)}
              onClick={() => toggleDay(i)}
              className={cn(
                "h-8 rounded border px-3 text-sm font-medium",
                s.window_days.includes(i) ? "border-navy bg-navy-soft text-navy" : "border-line bg-surface text-muted hover:text-ink",
              )}
            >
              {d}
            </button>
          ))}
        </div>
      </fieldset>
      <div className="flex flex-wrap items-center gap-3 sm:col-span-2 lg:col-span-4">
        <Button type="submit" variant="secondary" disabled={!dirty || action.isPending}>
          Save schedule
        </Button>
        {saved && !dirty && <span className="text-sm text-ok">Saved</span>}
        {action.error && <ErrorText>{action.error.message}</ErrorText>}
      </div>
    </form>
  );
}

export default function AgentPage() {
  const { data: agent, error } = useAgent();
  const { events, live } = useEventFeed(100);
  const [filter, setFilter] = useState("");
  const shown = useMemo(() => {
    const f = filter.trim().toLowerCase();
    return f ? events.filter((e) => e.message.toLowerCase().includes(f) || e.type.includes(f)) : events;
  }, [events, filter]);

  return (
    <>
      <PageHeader
        title="Agent & logs"
        description="Start and stop the agent, set when it searches, and watch what it does. It finds and scores jobs; it doesn't apply to anything yet."
      />

      {error && <ErrorText>{error.message}</ErrorText>}
      {!agent ? (
        !error && <Spinner />
      ) : (
        <>
          <Notices agent={agent} />
          <Status agent={agent} />
          <Section title="Schedule" className="mt-8" description="The agent only searches inside this window. Search now works any time.">
            <Schedule agent={agent} />
          </Section>
        </>
      )}

      <Section
        title="Activity log"
        className="mt-8"
        description="Every agent decision and action, plus your own changes. Secrets are never logged."
        actions={<Badge tone={live ? "ok" : "neutral"}>{live ? "Live" : "Reconnecting"}</Badge>}
      >
        <Input
          aria-label="Filter log"
          placeholder="Filter by text or event type"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          className="mb-3 max-w-sm"
        />
        <ActivityFeed events={shown} />
      </Section>
    </>
  );
}
