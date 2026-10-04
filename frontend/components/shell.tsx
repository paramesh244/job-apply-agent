"use client";

import { useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  BarChart3,
  Briefcase,
  ClipboardCheck,
  FileText,
  LayoutDashboard,
  LogOut,
  Plug,
  SlidersHorizontal,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";

import { Spinner } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { useAgent, useMe, useUsage } from "@/lib/hooks";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/overview", label: "Overview", icon: LayoutDashboard },
  { href: "/agent", label: "Agent & logs", icon: Activity },
  { href: "/jobs", label: "Jobs", icon: Briefcase },
  { href: "/review", label: "Review queue", icon: ClipboardCheck },
  { href: "/resumes", label: "Resumes", icon: FileText },
  { href: "/platforms", label: "Platforms", icon: Plug },
  { href: "/preferences", label: "Preferences", icon: SlidersHorizontal },
  { href: "/analytics", label: "Analytics", icon: BarChart3 },
];

function NavRail() {
  const path = usePathname();
  return (
    <nav aria-label="Main" className="flex flex-col gap-0.5">
      {NAV.map(({ href, label, icon: Icon }) => {
        const active = path === href || path.startsWith(`${href}/`);
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex items-center gap-2.5 rounded px-2.5 py-2 text-sm font-medium",
              active ? "bg-navy-soft text-navy" : "text-muted hover:bg-line/50 hover:text-ink",
            )}
          >
            <Icon className="h-4 w-4 shrink-0" aria-hidden />
            {label}
          </Link>
        );
      })}
    </nav>
  );
}

/** Persistent strip: agent state on the left, the amber "needs you" signal on the right. */
function FlightStrip() {
  const { data: usage } = useUsage();
  const { data: agent } = useAgent();
  // The "needs you" count arrives with the review queue (Phase 4).
  const needsYou = 0;
  const state = agent?.state ?? "stopped";
  const waiting = agent ? agent.queue.queued + agent.queue.running : 0;
  return (
    <div className="flex h-11 items-center gap-6 border-b border-line bg-surface px-5 text-sm">
      <Link href="/agent" className="flex min-w-0 items-center gap-2 hover:underline">
        <span
          className={cn(
            "h-2 w-2 shrink-0 rounded-full",
            state === "running" ? "animate-pulse bg-ok" : state === "paused" ? "bg-amber" : "bg-muted/50",
          )}
          aria-hidden
        />
        <span className="shrink-0 font-medium">Agent {state}</span>
        {agent?.current_action && <span className="hidden truncate text-muted lg:inline">· {agent.current_action}</span>}
      </Link>
      <span className="hidden shrink-0 text-muted sm:inline">{waiting ? `${waiting} in queue` : "Queue empty"}</span>
      {usage && (
        <span className="hidden text-muted md:inline">
          AI spend ${usage.month_spend_usd.toFixed(2)} of ${usage.monthly_budget_usd.toFixed(0)} this month
        </span>
      )}
      <Link
        href="/review"
        className={cn(
          "ml-auto flex items-center gap-2 rounded px-2.5 py-1 font-medium",
          needsYou ? "bg-amber text-white" : "text-muted hover:text-ink",
        )}
      >
        {needsYou ? `${needsYou} need you` : "Nothing needs you"}
      </Link>
    </div>
  );
}

function TosBanner() {
  const { data: me } = useMe();
  if (!me || me.tos_ack_at) return null;
  return (
    <div className="border-b border-amber/30 bg-amber-soft px-5 py-2.5 text-sm text-ink">
      <span className="font-semibold text-amber">Before you automate: </span>
      LinkedIn, Naukri and Indeed restrict automated access, and accounts can be limited.{" "}
      <Link href="/preferences#automation" className="font-medium text-navy underline underline-offset-2">
        Read the warning and turn on automation
      </Link>
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const { data: me, isLoading } = useMe();
  const router = useRouter();
  const qc = useQueryClient();

  async function signOut() {
    await api("/auth/logout", { method: "POST" }).catch(() => undefined);
    qc.clear();
    router.replace("/login");
  }

  if (isLoading || !me) {
    return (
      <div className="grid min-h-screen place-items-center">
        <Spinner />
      </div>
    );
  }

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-56 shrink-0 flex-col border-r border-line bg-surface px-3 py-4 md:flex">
        <Link href="/overview" className="mb-6 px-2.5 text-lg font-bold tracking-tight">
          JobPilot
        </Link>
        <NavRail />
        <div className="mt-auto border-t border-line px-2.5 pt-3">
          <p className="truncate text-sm font-medium">{me.full_name || me.email}</p>
          <p className="truncate text-xs text-muted">{me.email}</p>
          <button onClick={signOut} className="mt-2 flex items-center gap-1.5 text-sm text-muted hover:text-ink">
            <LogOut className="h-3.5 w-3.5" aria-hidden /> Sign out
          </button>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <FlightStrip />
        <TosBanner />
        {/* Mobile nav */}
        <div className="overflow-x-auto border-b border-line bg-surface px-3 py-2 md:hidden">
          <div className="flex w-max gap-1">
            {NAV.map((n) => (
              <Link key={n.href} href={n.href} className="rounded px-2.5 py-1.5 text-sm text-muted hover:text-ink">
                {n.label}
              </Link>
            ))}
          </div>
        </div>
        <main className="w-full max-w-6xl flex-1 px-5 py-6 md:px-8">{children}</main>
      </div>
    </div>
  );
}
