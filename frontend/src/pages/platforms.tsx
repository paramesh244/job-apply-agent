import { useMutation } from "@tanstack/react-query";
import { useState, type ChangeEvent, type FormEvent } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { ErrorText, Switch, Textarea } from "@/components/ui/form";
import { Badge, PageHeader, Spinner } from "@/components/ui/misc";
import { api, json } from "@/lib/api";
import { usePlatforms, useSetPlatform, useTogglePlatform } from "@/lib/hooks";
import type { PlatformItem } from "@/lib/types";
import { timeAgo } from "@/lib/utils";

function StatusBadge({ p }: { p: PlatformItem }) {
  if (p.status === "connected") return <Badge tone="ok">Connected</Badge>;
  if (p.status === "not_connected") return <Badge>Not connected</Badge>;
  return <Badge tone="amber">Needs sign-in</Badge>;
}

function statusText(p: PlatformItem) {
  if (p.status === "connected") {
    const since = p.captured_at ? `Connected ${timeAgo(p.captured_at)}` : "Connected";
    return `${since}. ${p.enabled ? "Switched on for the agent." : "Switched off."}`;
  }
  if (p.status === "not_connected") return "Sign in once so the agent can search and apply here.";
  return "The saved session stopped working. Connect again to keep using this platform.";
}

function PlatformRow({ p, loginWindow }: { p: PlatformItem; loginWindow: boolean }) {
  const setPlatform = useSetPlatform();
  const [pasting, setPasting] = useState(false);
  const [content, setContent] = useState("");
  const [error, setError] = useState<string | null>(null);

  const action = useMutation({
    mutationFn: (run: () => Promise<PlatformItem | void>) => run(),
    onMutate: () => setError(null),
    onSuccess: (res) => {
      if (res) setPlatform(res);
    },
    onError: (e: Error) => setError(e.message),
  });
  const busy = action.isPending;
  const call = (path: string, method: string, body?: unknown) =>
    api<PlatformItem>(`/platforms/${p.id}${path}`, { method, body: body === undefined ? undefined : json(body) });

  const openWindow = () => {
    setPasting(false);
    action.mutate(() => call("/login-window", "POST"));
  };
  const finishWindow = () => action.mutate(() => call("/login-window/finish", "POST"));
  const cancelWindow = () =>
    action.mutate(async () => {
      await call("/login-window", "DELETE");
      return { ...p, login_window_open: false };
    });
  const startPaste = () => {
    if (p.login_window_open) cancelWindow();
    setPasting(true);
  };
  const savePaste = (e: FormEvent) => {
    e.preventDefault();
    action.mutate(async () => {
      const res = await call("/session", "PUT", { content });
      setPasting(false);
      setContent("");
      return res;
    });
  };
  const disconnect = () => {
    if (!confirm(`Disconnect ${p.label}? The saved session is deleted and the agent stops using ${p.label}.`)) return;
    action.mutate(() => call("/session", "DELETE"));
  };
  const readFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) setContent(await file.text());
    e.target.value = "";
  };

  const connected = p.status === "connected";
  return (
    <li className="px-4 py-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <h2 className="font-semibold">{p.label}</h2>
            <StatusBadge p={p} />
          </div>
          <p className="mt-0.5 text-sm text-muted">{statusText(p)}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {busy && <Spinner />}
          {connected ? (
            <>
              <Button size="sm" variant="secondary" disabled={busy} onClick={loginWindow ? openWindow : startPaste}>
                Reconnect
              </Button>
              <Button size="sm" variant="danger" disabled={busy} onClick={disconnect}>
                Disconnect
              </Button>
            </>
          ) : (
            <>
              {loginWindow && (
                <Button size="sm" disabled={busy} onClick={openWindow}>
                  Connect
                </Button>
              )}
              <Button size="sm" variant={loginWindow ? "ghost" : "primary"} disabled={busy} onClick={startPaste}>
                Paste session file
              </Button>
            </>
          )}
        </div>
      </div>

      {p.login_window_open && (
        <div className="mt-3 rounded border border-navy/25 bg-navy-soft px-4 py-3 text-sm">
          <p className="font-medium">A browser window opened on this computer.</p>
          <p className="mt-1 max-w-2xl text-muted">
            Sign in to {p.label} there yourself, including any OTP, then come back here. If Google sign-in is blocked
            in that window, use your email or phone instead. JobPilot keeps only the signed-in session, never your
            password.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button size="sm" disabled={busy} onClick={finishWindow}>
              I&apos;ve signed in
            </Button>
            <Button size="sm" variant="secondary" disabled={busy} onClick={cancelWindow}>
              Cancel
            </Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={openWindow}>
              Reopen window
            </Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={startPaste}>
              Paste a session file instead
            </Button>
          </div>
        </div>
      )}

      {pasting && (
        <form onSubmit={savePaste} className="mt-3 rounded border border-line bg-paper px-4 py-3">
          <ol className="list-decimal space-y-0.5 pl-5 text-sm text-muted">
            <li>Sign in to {p.label} in your usual browser.</li>
            <li>
              With a cookie extension such as Cookie-Editor, export the cookies for {p.domain} as JSON.
            </li>
            <li>Paste the export below, or choose the file. Only {p.domain} cookies are kept, and they&apos;re encrypted.</li>
          </ol>
          <Textarea
            aria-label={`${p.label} session file`}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            rows={5}
            spellCheck={false}
            placeholder={`[{"name": "...", "value": "...", "domain": ".${p.domain}", ...}]`}
            className="mt-3 font-mono text-xs"
          />
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button type="submit" size="sm" disabled={busy || !content.trim()}>
              Save session
            </Button>
            <label className="inline-flex h-8 cursor-pointer items-center rounded border border-line bg-surface px-3 text-sm font-medium hover:bg-paper">
              Choose file
              <input type="file" accept=".json,application/json,text/plain" className="sr-only" onChange={readFile} />
            </label>
            <Button type="button" size="sm" variant="ghost" onClick={() => setPasting(false)}>
              Cancel
            </Button>
          </div>
        </form>
      )}

      {error && (
        <div className="mt-3">
          <ErrorText>{error}</ErrorText>
        </div>
      )}
    </li>
  );
}

/** Career sites: public job boards, so there's nothing to connect, only a switch. */
function PublicPlatformRow({ p, webSearch }: { p: PlatformItem; webSearch: boolean }) {
  const toggle = useTogglePlatform();
  return (
    <li className="px-4 py-4">
      <div className="flex flex-wrap items-start gap-x-4 gap-y-3">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <h2 className="font-semibold">{p.label}</h2>
            <Badge tone="navy">No sign-in needed</Badge>
          </div>
          <p className="mt-0.5 max-w-2xl text-sm text-muted">
            Companies&apos; own job pages. The agent finds companies&apos; job boards on the hiring systems most career
            sites use (Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Workday) in two ways: an AI web search for your
            search profiles&apos; titles and locations, and a lookup of companies it has seen hiring on other platforms.
            It reads each board and keeps the jobs that fit. Companies on a profile&apos;s never-apply list are skipped.
          </p>
          <p className="mt-1.5 max-w-2xl text-xs text-muted">
            When it&apos;s on, every active search profile uses it. Career sites don&apos;t show applicant counts, so
            each profile&apos;s &ldquo;When the applicant count isn&apos;t shown&rdquo; setting decides.
          </p>
        </div>
        <div className="flex items-center gap-2 pt-0.5">
          {toggle.isPending && <Spinner />}
          <span className="text-sm text-muted">{p.enabled ? "On" : "Off"}</span>
          <Switch
            label={`Let the agent search ${p.label}`}
            checked={p.enabled}
            disabled={toggle.isPending}
            onChange={(enabled) => toggle.mutate({ id: p.id, enabled })}
          />
        </div>
      </div>
      {!webSearch && (
        <p className="mt-3 max-w-2xl rounded border border-amber/30 bg-amber-soft px-3 py-2 text-sm">
          AI web search is off: add <code className="rounded-sm bg-surface px-1">OPENAI_API_KEY</code> to backend/.env
          and restart the backend. Until then the agent only checks the boards of companies it has seen.
        </p>
      )}
      {toggle.error && (
        <div className="mt-3">
          <ErrorText>{toggle.error.message}</ErrorText>
        </div>
      )}
    </li>
  );
}

export default function PlatformsPage() {
  const { data, error } = usePlatforms();
  return (
    <>
      <PageHeader
        title="Platforms"
        description={
          <>
            Connect the job sites the agent may use. You sign in yourself and JobPilot keeps only the encrypted
            session, never your password. Switch connected platforms on or off on the{" "}
            <Link to="/overview" className="text-navy underline underline-offset-2">
              Overview
            </Link>
            .
          </>
        }
      />
      {error && <ErrorText>{error.message}</ErrorText>}
      {!data ? (
        !error && <Spinner />
      ) : (
        <ul className="divide-y divide-line rounded-lg border border-line bg-surface">
          {data.platforms.map((p) =>
            p.needs_session ? (
              <PlatformRow key={p.id} p={p} loginWindow={data.login_window_available} />
            ) : (
              <PublicPlatformRow key={p.id} p={p} webSearch={data.career_web_search} />
            ),
          )}
        </ul>
      )}
    </>
  );
}
