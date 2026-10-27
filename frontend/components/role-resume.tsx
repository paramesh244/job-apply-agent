"use client";

import { useMutation } from "@tanstack/react-query";
import { Download, FileText, Upload } from "lucide-react";
import Link from "next/link";
import { useRef, useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { ErrorText } from "@/components/ui/form";
import { Badge, Spinner } from "@/components/ui/misc";
import { api, ApiError } from "@/lib/api";
import type { ChosenResume, RoleResume } from "@/lib/types";

/** Downloads the file behind an endpoint that returns a signed `{ url }`. */
export function UrlDownload({ path, title, children }: { path: string; title?: string; children: ReactNode }) {
  const [error, setError] = useState<string>();
  const download = useMutation({
    mutationFn: () => api<{ url: string }>(path),
    // Served as an attachment, so this downloads without leaving the page.
    onSuccess: ({ url }) => {
      setError(undefined);
      window.location.assign(url);
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : "Download failed. Try again."),
  });
  return (
    <span className="inline-flex flex-col gap-1">
      <Button type="button" variant="secondary" size="sm" onClick={() => download.mutate()} disabled={download.isPending} title={title}>
        {download.isPending ? <Spinner className="h-3.5 w-3.5" /> : <Download className="h-3.5 w-3.5" aria-hidden />}
        {children}
      </Button>
      {error && <ErrorText>{error}</ErrorText>}
    </span>
  );
}

/**
 * The resume for one search profile, inside its form. Choosing or removing a file is only staged
 * here; the form uploads or deletes it when the profile is saved.
 */
export function RoleResumePicker({
  profileId,
  current,
  file,
  remove,
  onFile,
  onRemove,
}: {
  profileId?: string;
  current?: RoleResume;
  file: File | null;
  remove: boolean;
  onFile: (f: File | null) => void;
  onRemove: (v: boolean) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const shown = file?.name ?? (remove ? null : current?.filename);
  return (
    <div className="flex flex-col gap-2">
      <input
        ref={input}
        type="file"
        accept=".pdf,.docx,.txt"
        className="sr-only"
        aria-label="Resume file for this search profile"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) {
            onFile(f);
            onRemove(false);
          }
          e.target.value = "";
        }}
      />
      <div className="flex flex-wrap items-center gap-2">
        {shown ? (
          <span className="inline-flex min-w-0 items-center gap-1.5 text-sm font-medium">
            <FileText className="h-4 w-4 shrink-0 text-muted" aria-hidden />
            <span className="truncate">{shown}</span>
            {file && <Badge tone="navy">Uploads when you save</Badge>}
          </span>
        ) : (
          <span className="text-sm text-muted">
            {remove ? "Removed when you save." : "No resume yet."}
          </span>
        )}
        <Button type="button" variant="secondary" size="sm" onClick={() => input.current?.click()}>
          <Upload className="h-3.5 w-3.5" aria-hidden />
          {shown ? "Replace" : "Choose file"}
        </Button>
        {current && profileId && !file && !remove && (
          <UrlDownload path={`/search-profiles/${profileId}/resume/url`} title={current.filename}>
            Download
          </UrlDownload>
        )}
        {file && (
          <Button type="button" variant="ghost" size="sm" onClick={() => onFile(null)}>
            Don&apos;t upload
          </Button>
        )}
        {current && !file && (
          <Button type="button" variant={remove ? "ghost" : "danger"} size="sm" onClick={() => onRemove(!remove)}>
            {remove ? "Keep it" : "Remove"}
          </Button>
        )}
      </div>
    </div>
  );
}

/** With tailoring off: which uploaded resume the job uses, and why. */
export function ChosenResumePanel({ chosen }: { chosen: ChosenResume }) {
  return (
    <section className="rounded-lg border border-line bg-surface p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-base font-semibold">Resume for this job</h2>
          <p className="mt-1 text-sm text-muted">
            {chosen.id ? (
              <>
                Your <span className="font-medium text-ink">{chosen.search_profile}</span> resume, sent exactly as you uploaded it.
              </>
            ) : (
              "None of your search profiles has a resume, so your master resume is sent as you uploaded it."
            )}
          </p>
        </div>
        {chosen.id && chosen.search_profile_id ? (
          <UrlDownload path={`/search-profiles/${chosen.search_profile_id}/resume/url`} title={chosen.filename ?? undefined}>
            {chosen.filename}
          </UrlDownload>
        ) : (
          <UrlDownload path="/profile/source-url">Master resume</UrlDownload>
        )}
      </div>
      {chosen.reason && <p className="mt-3 text-sm">Picked as the best fit: it {chosen.reason}.</p>}
      <p className="mt-3 text-xs text-muted">
        Tailored resumes are switched off.{" "}
        <Link href="/preferences#resumes" className="font-medium text-navy hover:underline">
          Change this in Preferences
        </Link>
      </p>
    </section>
  );
}
