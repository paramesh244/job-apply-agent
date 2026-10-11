"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Pencil, Upload } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";

import { ProfileEditor } from "@/components/profile-editor";
import { isProfileEmpty, ProfileView } from "@/components/profile-view";
import { countsLine, RESUME_STATUS, ResumeDownload } from "@/components/tailored-resume";
import { Button } from "@/components/ui/button";
import { ErrorText } from "@/components/ui/form";
import { Badge, EmptyState, PageHeader, Section, Spinner } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import type { Profile, ProfileVersion, TailoredItem } from "@/lib/types";
import { formatDateTime, timeAgo } from "@/lib/utils";

function UploadButton({ label, onUploaded }: { label: string; onUploaded: (p: Profile) => void }) {
  const qc = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string>();
  const upload = useMutation({
    mutationFn: (file: File) => {
      const fd = new FormData();
      fd.append("file", file);
      return api<Profile>("/profile/upload", { method: "POST", body: fd });
    },
    onSuccess: (p) => {
      setError(undefined);
      onUploaded(p);
      qc.setQueryData(["profile"], p);
      qc.invalidateQueries({ queryKey: ["profile-versions"] });
      qc.invalidateQueries({ queryKey: ["answer-suggestions"] });
      qc.invalidateQueries({ queryKey: ["usage"] });
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : "Upload failed. Try again."),
  });

  return (
    <div className="flex flex-col gap-2">
      <input
        ref={input}
        type="file"
        accept=".pdf,.docx,.txt"
        className="sr-only"
        aria-label="Resume file"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) upload.mutate(f);
          e.target.value = "";
        }}
      />
      <div className="flex items-center gap-3">
        <Button onClick={() => input.current?.click()} disabled={upload.isPending}>
          {upload.isPending ? <Spinner className="border-white/40 border-t-white" /> : <Upload className="h-4 w-4" />}
          {upload.isPending ? "Reading your resume..." : label}
        </Button>
        <span className="text-xs text-muted">PDF, DOCX or TXT, up to 10 MB</span>
      </div>
      <ErrorText>{error}</ErrorText>
    </div>
  );
}

/** Shown after an upload so it's clear what was read automatically and what to check. */
function ReadNotice({ profile, onDismiss }: { profile: Profile; onDismiss: () => void }) {
  const d = profile.data;
  const found = [
    [d.experience.length, "role"],
    [d.skills.length, "skill"],
    [d.projects.length, "project"],
    [d.education.length, "education entry"],
  ] as const;
  const nothing = found.every(([n]) => n === 0) && !d.contact.name && !d.contact.email;
  const plural = (n: number, noun: string) => `${n} ${n === 1 ? noun : noun.endsWith("y") ? `${noun.slice(0, -1)}ies` : `${noun}s`}`;
  return (
    <div role="status" className={`rounded-lg border px-4 py-3 text-sm ${nothing ? "border-amber/30 bg-amber-soft" : "border-navy/25 bg-navy-soft"}`}>
      {nothing ? (
        <p>
          <span className="font-semibold">No sections were recognised in this file.</span> Fill them in below, or upload a
          DOCX or a PDF exported from your editor.
        </p>
      ) : (
        <p>
          <span className="font-semibold">
            Found {found.map(([n, noun]) => plural(n, noun)).join(", ")}
            {profile.read_with === "offline" ? ", read without AI." : "."}
          </span>{" "}
          Check each section below and fix anything that was missed or put in the wrong place
          {profile.read_with === "offline" ? " (two-column and designed layouts are the hardest to read)" : ""}, then save.
        </p>
      )}
      <button onClick={onDismiss} className="mt-1 text-sm font-medium text-navy hover:underline">
        Dismiss
      </button>
    </div>
  );
}

function DownloadOriginalButton({ filename }: { filename: string }) {
  const [error, setError] = useState<string>();
  const download = useMutation({
    mutationFn: () => api<{ url: string }>("/profile/source-url"),
    // The link is served as an attachment, so this downloads without leaving the page (and,
    // unlike opening a new tab after an await, can't be stopped by a pop-up blocker).
    onSuccess: ({ url }) => window.location.assign(url),
    onError: (e) => setError(e instanceof ApiError ? e.message : "Download failed. Try again."),
  });
  return (
    <div className="flex flex-col gap-2">
      <Button variant="secondary" onClick={() => download.mutate()} disabled={download.isPending} title={filename}>
        {download.isPending ? <Spinner /> : <Download className="h-4 w-4" aria-hidden />}
        Download original
      </Button>
      <ErrorText>{error}</ErrorText>
    </div>
  );
}

function Versions() {
  const { data } = useQuery({ queryKey: ["profile-versions"], queryFn: () => api<ProfileVersion[]>("/profile/versions") });
  if (!data?.length) return null;
  return (
    <ul className="divide-y divide-line rounded-lg border border-line bg-surface text-sm">
      {data.map((v) => (
        <li key={v.id} className="flex items-center gap-3 px-4 py-2.5">
          <span className="w-10 font-medium tabular-nums">v{v.version}</span>
          <span className="text-muted">{formatDateTime(v.created_at)}</span>
          <span className="truncate text-muted">{v.source_filename}</span>
          {v.is_current && (
            <span className="ml-auto">
              <Badge tone="ok">Current</Badge>
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

function TailoredList() {
  const list = useQuery({ queryKey: ["tailored"], queryFn: () => api<TailoredItem[]>("/resumes/tailored") });
  if (list.isLoading) return <Spinner />;
  if (list.error) return <ErrorText>{list.error.message}</ErrorText>;
  if (!list.data?.length) {
    return (
      <EmptyState title="None yet">
        A tailored resume is made for each matched job. It&apos;s checked claim by claim against this profile and
        shown next to its changes before anything is sent.
      </EmptyState>
    );
  }
  return (
    <ul className="divide-y divide-line rounded-lg border border-line bg-surface">
      {list.data.map((r) => {
        const status = RESUME_STATUS[r.validation_status];
        return (
          <li key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
            <div className="min-w-0 flex-1">
              <Link href={`/jobs/${r.application_id}`} className="font-semibold hover:text-navy hover:underline">
                {r.job_title}
              </Link>
              <span className="text-muted"> at {r.company}</span>
              <p className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-muted">
                <Badge tone={status.tone}>{status.label}</Badge>
                {r.method === "offline" ? "Your own wording, reordered." : countsLine(r.counts)}
                <span>{timeAgo(r.created_at)}</span>
              </p>
            </div>
            <div className="flex gap-2">
              <ResumeDownload id={r.id} format="pdf" />
              <ResumeDownload id={r.id} format="docx" />
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export default function ResumesPage() {
  const [justRead, setJustRead] = useState<Profile | null>(null);
  // null = not chosen yet: a blank profile opens in the editor, anything else in the read-only view.
  const [editing, setEditing] = useState<boolean | null>(null);
  const uploaded = (p: Profile) => {
    setJustRead(p);
    setEditing(true); // check what was read before saving
  };
  const profile = useQuery({
    queryKey: ["profile"],
    queryFn: () =>
      api<Profile>("/profile").catch((e) => {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }),
  });

  return (
    <>
      <PageHeader
        title="Resumes"
        description="Your master resume is the only source for tailored resumes. They can reword and reorder it, never add to it."
        actions={
          profile.data ? (
            <div className="flex flex-wrap items-start gap-2">
              {profile.data.source_filename && <DownloadOriginalButton filename={profile.data.source_filename} />}
              <UploadButton label="Replace with new upload" onUploaded={uploaded} />
            </div>
          ) : null
        }
      />
      {profile.isLoading ? (
        <Spinner />
      ) : !profile.data ? (
        <EmptyState title="Upload your master resume" action={<UploadButton label="Upload resume" onUploaded={uploaded} />}>
          JobPilot reads it into structured sections you can check and edit. Use your most complete resume: anything
          missing here can&apos;t appear on a tailored version.
        </EmptyState>
      ) : (
        <div className="flex flex-col gap-8">
          {justRead?.id === profile.data.id && editing && (
            <ReadNotice profile={justRead} onDismiss={() => setJustRead(null)} />
          )}
          {(editing ?? isProfileEmpty(profile.data.data)) ? (
            <Section
              title={`Editing master profile, version ${profile.data.version}`}
              description="Saving creates a new version. Older tailored resumes keep pointing at the version they used."
            >
              <ProfileEditor
                key={profile.data.id}
                profile={profile.data}
                onSaved={() => {
                  setJustRead(null);
                  setEditing(false);
                }}
                onCancel={() => {
                  setJustRead(null);
                  setEditing(false);
                }}
              />
            </Section>
          ) : (
            <Section
              title={`Master profile, version ${profile.data.version}`}
              description="Every save creates a new version. Older tailored resumes keep the version they used."
              actions={
                <Button variant="secondary" size="sm" onClick={() => setEditing(true)}>
                  <Pencil className="h-3.5 w-3.5" aria-hidden /> Edit
                </Button>
              }
            >
              <ProfileView data={profile.data.data} />
            </Section>
          )}
          <Section title="Versions">
            <Versions />
          </Section>
          <Section
            title="Tailored resumes"
            description="The current version for each job. Open a job to see what changed and how each claim was checked."
          >
            <TailoredList />
          </Section>
        </div>
      )}
    </>
  );
}
