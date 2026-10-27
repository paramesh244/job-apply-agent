"use client";

import { useQuery } from "@tanstack/react-query";
import { Check } from "lucide-react";
import Link from "next/link";

import { ActivityFeed } from "@/components/activity-feed";
import { ErrorText, Switch } from "@/components/ui/form";
import { PageHeader, Section, Spinner } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import { useEventFeed, useMe, usePlatforms, useTogglePlatform } from "@/lib/hooks";
import type { Answer, Profile, SearchProfile } from "@/lib/types";
import { cn } from "@/lib/utils";

function useSetupState() {
  const profile = useQuery({
    queryKey: ["profile"],
    queryFn: () =>
      api<Profile>("/profile").catch((e) => {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }),
  });
  const searchProfiles = useQuery({ queryKey: ["search-profiles"], queryFn: () => api<SearchProfile[]>("/search-profiles") });
  const answers = useQuery({ queryKey: ["answers"], queryFn: () => api<Answer[]>("/answers") });
  return { profile: profile.data, searchProfiles: searchProfiles.data, answers: answers.data };
}

/** One switch per platform: the agent only searches and applies where it's on. */
function PlatformSwitches() {
  const { data } = usePlatforms();
  const toggle = useTogglePlatform();
  if (!data) return <Spinner />;
  return (
    <>
      <ul className="grid gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-2 lg:grid-cols-3">
        {data.platforms.map((p) => {
          const connected = p.status === "connected" || !p.needs_session;
          return (
            <li key={p.id} className="flex items-center gap-3 bg-surface px-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="font-medium">{p.label}</p>
                <p className="text-sm text-muted">
                  {connected ? (
                    !p.searchable ? (
                      `${p.enabled ? "On" : "Off"} · searching it comes later`
                    ) : p.enabled ? (
                      "On: the agent searches it"
                    ) : (
                      "Off"
                    )
                  ) : (
                    <Link href="/platforms" className="text-navy hover:underline">
                      {p.status === "not_connected" ? "Connect to use" : "Reconnect to use"}
                    </Link>
                  )}
                </p>
              </div>
              <Switch
                label={`Let the agent apply on ${p.label}`}
                checked={p.enabled}
                // Switching off always works; switching on needs a working session.
                disabled={toggle.isPending || (!connected && !p.enabled)}
                onChange={(enabled) => toggle.mutate({ id: p.id, enabled })}
              />
            </li>
          );
        })}
      </ul>
      {toggle.error && (
        <div className="mt-3">
          <ErrorText>{toggle.error.message}</ErrorText>
        </div>
      )}
    </>
  );
}

export default function OverviewPage() {
  const { data: me } = useMe();
  const { profile, searchProfiles, answers } = useSetupState();
  const { data: platforms } = usePlatforms();
  const { events } = useEventFeed(15);

  // These steps are a real sequence: each one feeds the next.
  const steps = [
    { done: !!profile, title: "Upload your master resume", body: "It becomes the only source of truth for every tailored resume.", href: "/resumes" },
    { done: !!searchProfiles?.length, title: "Describe the jobs you want", body: "Titles, skills, locations, and the freshness and competition limits.", href: "/preferences" },
    { done: (answers?.length ?? 0) >= 3, title: "Save your common answers", body: "Notice period, CTC, links. Asked on almost every application.", href: "/preferences#answers" },
    { done: !!platforms?.platforms.some((p) => p.status === "connected" || (!p.needs_session && p.enabled)), title: "Connect a job platform", body: "Sign in to LinkedIn, Naukri or another site so the agent can apply there.", href: "/platforms" },
    { done: !!me?.tos_ack_at, title: "Review the automation warning", body: "Required before anything is submitted on your behalf.", href: "/preferences#automation" },
  ];
  const remaining = steps.filter((s) => !s.done).length;

  return (
    <>
      <PageHeader
        title={me?.full_name ? `Hi, ${me.full_name.split(" ")[0]}` : "Overview"}
        description={
          remaining
            ? `${remaining} setup step${remaining > 1 ? "s" : ""} left before JobPilot can start searching.`
            : "Setup is complete. Start the agent from Agent & logs; matches show up under Jobs."
        }
      />

      <Section title="Setup">
        <ol className="grid gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-2">
          {steps.map((s, i) => (
            // An odd last step spans both columns so the grid has no empty cell.
            <li key={s.title} className={cn("bg-surface", i === steps.length - 1 && steps.length % 2 && "sm:col-span-2")}>
              <Link href={s.href} className="flex h-full gap-3 p-4 hover:bg-paper">
                <span
                  className={cn(
                    "grid h-6 w-6 shrink-0 place-items-center rounded-full text-xs font-semibold",
                    s.done ? "bg-ok text-white" : "border border-line text-muted",
                  )}
                  aria-hidden
                >
                  {s.done ? <Check className="h-3.5 w-3.5" /> : i + 1}
                </span>
                <span>
                  <span className={cn("block font-medium", s.done && "text-muted line-through decoration-line")}>
                    {s.title}
                  </span>
                  <span className="text-sm text-muted">{s.body}</span>
                </span>
              </Link>
            </li>
          ))}
        </ol>
      </Section>

      <Section
        title="Platforms"
        className="mt-8"
        description="The agent only searches and applies on platforms that are switched on."
        actions={<Link href="/platforms" className="text-sm text-navy hover:underline">Manage connections</Link>}
      >
        <PlatformSwitches />
      </Section>

      <Section title="Recent activity" className="mt-8" actions={<Link href="/agent" className="text-sm text-navy hover:underline">Open full log</Link>}>
        <ActivityFeed events={events.slice(0, 15)} compact />
      </Section>
    </>
  );
}
