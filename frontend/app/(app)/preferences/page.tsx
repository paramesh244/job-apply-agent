"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { AnswerBank } from "@/components/answer-bank";
import { SearchProfileForm } from "@/components/search-profile-form";
import { Button } from "@/components/ui/button";
import { ErrorText, Switch } from "@/components/ui/form";
import { Badge, EmptyState, PageHeader, Section } from "@/components/ui/misc";
import { api, ApiError, json } from "@/lib/api";
import { useMe, usePreferences, useRoleResumes } from "@/lib/hooks";
import type { Preferences, SearchProfile, User } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const modeTone = { review: "navy", dry_run: "neutral", auto: "amber" } as const;
const modeLabel = { review: "Review", dry_run: "Dry run", auto: "Auto" } as const;

function SearchProfiles() {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["search-profiles"], queryFn: () => api<SearchProfile[]>("/search-profiles") });
  const { data: prefs } = usePreferences();
  const { data: roleResumes } = useRoleResumes();
  const [editing, setEditing] = useState<SearchProfile | "new" | null>(null);
  const remove = useMutation({
    mutationFn: (id: string) => api(`/search-profiles/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["search-profiles"] });
      qc.invalidateQueries({ queryKey: ["role-resumes"] });
    },
  });

  if (editing) {
    return <SearchProfileForm initial={editing === "new" ? undefined : editing} onDone={() => setEditing(null)} />;
  }
  if (!data) return null;
  if (!data.length) {
    return (
      <EmptyState title="No search profiles yet" action={<Button onClick={() => setEditing("new")}>Create search profile</Button>}>
        A search profile is one kind of job you want, for example &quot;AI Engineer in Bengaluru&quot; or
        &quot;Full-stack, remote&quot;. Each has its own titles, skills, limits and apply mode.
      </EmptyState>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <ul className="divide-y divide-line rounded-lg border border-line bg-surface">
        {data.map((sp) => {
          const resume = roleResumes?.find((r) => r.search_profile_id === sp.id);
          return (
            <li key={sp.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="flex items-center gap-2 font-medium">
                  {sp.name}
                  <Badge tone={modeTone[sp.mode]}>{modeLabel[sp.mode]}</Badge>
                  {!sp.is_active && <Badge>Paused</Badge>}
                </p>
                <p className="truncate text-sm text-muted">
                  {[sp.titles.slice(0, 3).join(", "), sp.locations.join(", "), sp.platforms.join(", ")].filter(Boolean).join("  /  ")}
                </p>
                <p className="text-xs text-muted">
                  Posted within {sp.max_post_age_hours} h, at most {sp.max_applicants} applicants, score {sp.score_threshold}+
                </p>
                <p className="mt-0.5 flex items-center gap-1.5 text-xs text-muted">
                  {resume ? (
                    <>Resume: <span className="truncate font-medium text-ink">{resume.filename}</span></>
                  ) : prefs?.tailor_resumes === false ? (
                    <Badge tone="amber">No resume uploaded</Badge>
                  ) : (
                    "No resume uploaded"
                  )}
                </p>
              </div>
              <div className="flex gap-1.5">
                <Button size="sm" variant="secondary" onClick={() => setEditing(sp)}>
                  Edit
                </Button>
                <Button
                  size="sm"
                  variant="danger"
                  onClick={() => window.confirm(`Delete "${sp.name}"?`) && remove.mutate(sp.id)}
                >
                  Delete
                </Button>
              </div>
            </li>
          );
        })}
      </ul>
      <div>
        <Button variant="secondary" onClick={() => setEditing("new")}>
          Add search profile
        </Button>
      </div>
    </div>
  );
}

function ResumeMode() {
  const qc = useQueryClient();
  const prefs = usePreferences();
  const { data: profiles } = useQuery({ queryKey: ["search-profiles"], queryFn: () => api<SearchProfile[]>("/search-profiles") });
  const { data: roleResumes } = useRoleResumes();
  const save = useMutation({
    mutationFn: (tailor_resumes: boolean) => api<Preferences>("/me/preferences", { method: "PUT", body: json({ tailor_resumes }) }),
    onSuccess: (p) => {
      qc.setQueryData(["preferences"], p);
      qc.invalidateQueries({ queryKey: ["job-resume"] });
    },
  });
  if (!prefs.data) return prefs.error ? <ErrorText>{prefs.error.message}</ErrorText> : null;
  const on = prefs.data.tailor_resumes;
  const missing = (profiles ?? []).filter((sp) => !roleResumes?.some((r) => r.search_profile_id === sp.id)).map((sp) => sp.name);
  return (
    <div className="flex max-w-3xl flex-col gap-3 rounded-lg border border-line bg-surface p-5">
      <div className="flex items-start justify-between gap-4">
        <div className="text-sm">
          <p className="font-medium">Tailor a resume for each job</p>
          <p className="mt-0.5 text-muted">
            {on
              ? "On: every matched job gets your master resume reworded and reordered for it, with each claim checked against your profile."
              : "Off: every matched job gets the resume you uploaded on the search profile that fits it best (for example, a plain Node.js backend job gets your Node.js backend resume, not your Node.js + AI one). It's sent exactly as uploaded."}
          </p>
        </div>
        <Switch checked={on} onChange={(v) => save.mutate(v)} disabled={save.isPending} label="Tailor a resume for each job" />
      </div>
      {!on && profiles && missing.length > 0 && (
        <p className="rounded border border-amber/30 bg-amber-soft px-3 py-2 text-sm">
          {missing.length === profiles.length
            ? "None of your search profiles has a resume yet, so your master resume is sent as uploaded. Edit a search profile above to add one."
            : `No resume on ${missing.join(", ")}, so ${missing.length === 1 ? "it isn't" : "they aren't"} considered. Edit ${missing.length === 1 ? "it" : "them"} above to add one.`}
        </p>
      )}
      {save.error && <ErrorText>{save.error instanceof ApiError ? save.error.message : "Couldn't save. Try again."}</ErrorText>}
    </div>
  );
}

function AutomationWarning() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const ack = useMutation({
    mutationFn: () => api<User>("/me/tos-ack", { method: "POST", body: json({ accept: true }) }),
    onSuccess: (u) => qc.setQueryData(["me"], u),
  });
  if (!me) return null;
  return (
    <div className="max-w-3xl rounded-lg border border-amber/40 bg-amber-soft p-5 text-sm leading-6">
      <p>
        LinkedIn, Naukri and Indeed restrict automated access in their terms of service. Using automation can get
        your accounts rate-limited or suspended. JobPilot keeps that risk low but can&apos;t remove it:
      </p>
      <ul className="mt-2 list-disc space-y-1 pl-5">
        <li>New search profiles start in Review mode. Nothing is submitted until you approve it.</li>
        <li>Daily and hourly limits are conservative, with random pauses between applications.</li>
        <li>It never solves CAPTCHAs. A CAPTCHA, login prompt or 2FA stops the job and asks you.</li>
        <li>It never invents experience, skills, employers or dates on your resume.</li>
        <li>Salary, legal and unusual questions come to you instead of being guessed.</li>
      </ul>
      {me.tos_ack_at ? (
        <p className="mt-4 font-medium text-ok">You acknowledged this on {formatDateTime(me.tos_ack_at)}.</p>
      ) : (
        <Button variant="attention" className="mt-4" onClick={() => ack.mutate()} disabled={ack.isPending}>
          I understand the risk, turn on automation
        </Button>
      )}
    </div>
  );
}

export default function PreferencesPage() {
  return (
    <>
      <PageHeader title="Preferences" description="What to search for, how to apply, and the answers you give on every form." />
      <Section title="Search profiles" description="Each profile runs its own search with its own rules.">
        <SearchProfiles />
      </Section>
      <div id="resumes" className="mt-8 scroll-mt-16">
        <Section
          title="Resumes"
          description="Tailor a resume to every job, or send the resumes you wrote for each kind of role."
        >
          <ResumeMode />
        </Section>
      </div>
      <div id="answers" className="mt-8 scroll-mt-16">
        <Section
          title="Common answers"
          description="Saved once and reused on application forms. Anything not covered here, or sensitive and unclear, is sent to you instead of guessed."
        >
          <AnswerBank />
        </Section>
      </div>
      <div id="automation" className="mt-8 scroll-mt-16">
        <Section title="Automation warning">
          <AutomationWarning />
        </Section>
      </div>
    </>
  );
}
