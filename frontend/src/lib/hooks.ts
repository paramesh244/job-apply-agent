import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { api, json } from "@/lib/api";
import type { Agent, EventItem, PlatformItem, PlatformsResponse, Preferences, RoleResume, Usage, User } from "@/lib/types";

export function useMe() {
  return useQuery({ queryKey: ["me"], queryFn: () => api<User>("/me"), staleTime: 60_000 });
}

export function useUsage() {
  return useQuery({ queryKey: ["usage"], queryFn: () => api<Usage>("/me/usage"), staleTime: 60_000 });
}

export function usePreferences() {
  return useQuery({ queryKey: ["preferences"], queryFn: () => api<Preferences>("/me/preferences") });
}

/** The resume uploaded on each search profile (profiles without one are left out). */
export function useRoleResumes() {
  return useQuery({ queryKey: ["role-resumes"], queryFn: () => api<RoleResume[]>("/search-profiles/resumes") });
}

/** Agent status. Polls faster while it's doing something, so the current action stays fresh. */
export function useAgent() {
  return useQuery({
    queryKey: ["agent"],
    queryFn: () => api<Agent>("/agent"),
    refetchInterval: (q) => {
      const a = q.state.data;
      return a && (a.state === "running" || a.queue.queued + a.queue.running > 0) ? 4000 : 30000;
    },
  });
}

/** Start / pause / stop / run-now / settings: every call returns the new agent status. */
export function useAgentAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown }) =>
      api<Agent>(`/agent${path}`, { method: body === undefined ? "POST" : "PUT", body: body === undefined ? undefined : json(body) }),
    onSuccess: (a) => {
      qc.setQueryData(["agent"], a);
      qc.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
}

export function usePlatforms() {
  return useQuery({ queryKey: ["platforms"], queryFn: () => api<PlatformsResponse>("/platforms") });
}

/** Put one updated platform (as returned by any /platforms/{id} call) into the cached list. */
export function useSetPlatform() {
  const qc = useQueryClient();
  return (p: PlatformItem) =>
    qc.setQueryData<PlatformsResponse>(["platforms"], (prev) =>
      prev && { ...prev, platforms: prev.platforms.map((x) => (x.id === p.id ? p : x)) },
    );
}

/** Switch a platform on or off for the agent. */
export function useTogglePlatform() {
  const setPlatform = useSetPlatform();
  return useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) =>
      api<PlatformItem>(`/platforms/${id}`, { method: "PATCH", body: json({ enabled }) }),
    onSuccess: setPlatform,
  });
}

/**
 * Recent history from /events plus live updates over SSE (EventSource reconnects on its own and
 * resumes from Last-Event-ID).
 */
export function useEventFeed(limit = 50) {
  const [events, setEvents] = useState<EventItem[]>([]);
  const [live, setLive] = useState(false);
  const seen = useRef(new Set<number>());

  useEffect(() => {
    let cancelled = false;
    api<EventItem[]>(`/events?limit=${limit}`)
      .then((rows) => {
        if (cancelled) return;
        rows.forEach((r) => seen.current.add(r.id));
        setEvents((prev) => [...prev, ...rows].sort((a, b) => b.id - a.id).slice(0, 500));
      })
      .catch(() => undefined);

    const es = new EventSource("/api/events/stream", { withCredentials: true });
    es.onopen = () => setLive(true);
    es.onerror = () => setLive(false);
    es.onmessage = (msg) => {
      const ev = JSON.parse(msg.data) as EventItem;
      if (seen.current.has(ev.id)) return;
      seen.current.add(ev.id);
      setEvents((prev) => [ev, ...prev].slice(0, 500));
    };
    return () => {
      cancelled = true;
      es.close();
    };
  }, [limit]);

  return { events, live };
}

/** Tab title as "<title> · JobPilot"; pages that don't set one show plain "JobPilot". */
export function useTitle(title: string) {
  useEffect(() => {
    document.title = `${title} · JobPilot`;
    return () => {
      document.title = "JobPilot";
    };
  }, [title]);
}
