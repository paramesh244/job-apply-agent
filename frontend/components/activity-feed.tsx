"use client";

import { Badge } from "@/components/ui/misc";
import type { EventItem } from "@/lib/types";
import { formatDateTime, timeAgo } from "@/lib/utils";

const actorTone = { agent: "navy", user: "neutral", system: "neutral" } as const;

export function ActivityFeed({ events, compact = false }: { events: EventItem[]; compact?: boolean }) {
  if (!events.length) return <p className="text-sm text-muted">No activity yet.</p>;
  return (
    <ol className="divide-y divide-line rounded-lg border border-line bg-surface">
      {events.map((e) => (
        <li key={e.id} className="flex items-baseline gap-3 px-4 py-2.5 text-sm">
          <time dateTime={e.created_at} title={formatDateTime(e.created_at)} className="w-20 shrink-0 text-xs text-muted">
            {timeAgo(e.created_at)}
          </time>
          <span className={e.level === "error" ? "text-bad" : e.level === "warning" ? "text-amber" : undefined}>
            {e.message}
          </span>
          {!compact && (
            <span className="ml-auto flex shrink-0 items-center gap-2">
              <Badge tone={actorTone[e.actor]}>{e.actor}</Badge>
              <span className="hidden text-xs text-muted lg:inline">{e.type}</span>
            </span>
          )}
        </li>
      ))}
    </ol>
  );
}
