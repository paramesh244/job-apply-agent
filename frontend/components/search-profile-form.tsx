"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type ReactNode } from "react";

import { RoleResumePicker } from "@/components/role-resume";
import { Button } from "@/components/ui/button";
import { Checkbox, ErrorText, Field, Input, Select } from "@/components/ui/form";
import { TagInput } from "@/components/ui/tag-input";
import { api, ApiError, json } from "@/lib/api";
import { useMe, usePreferences, useRoleResumes } from "@/lib/hooks";
import type { ApplyMode, SearchProfile, SearchProfileInput, WorkMode } from "@/lib/types";
import { cn } from "@/lib/utils";

export const EMPTY_PROFILE: SearchProfileInput = {
  name: "",
  is_active: true,
  titles: [],
  keywords: [],
  must_have_skills: [],
  nice_skills: [],
  locations: [],
  work_modes: [],
  job_types: [],
  platforms: ["naukri", "linkedin", "indeed"],
  company_blacklist: [],
  company_whitelist: [],
  exp_min: null,
  exp_max: null,
  salary_min: null,
  salary_max: null,
  currency: "INR",
  max_post_age_hours: 24,
  max_applicants: 10,
  unknown_applicants_policy: "allow",
  score_threshold: 65,
  scoring_weights: { skills: 40, title: 20, experience: 15, location: 15, salary: 10 },
  mode: "review",
  naukri_swap_profile_resume: true,
};

const PLATFORMS = [
  { id: "naukri", label: "Naukri" },
  { id: "linkedin", label: "LinkedIn" },
  { id: "indeed", label: "Indeed" },
  { id: "foundit", label: "Foundit" },
  { id: "instahyre", label: "Instahyre" },
  { id: "wellfound", label: "Wellfound" },
];
const WORK_MODES: { id: WorkMode; label: string }[] = [
  { id: "remote", label: "Remote" },
  { id: "hybrid", label: "Hybrid" },
  { id: "onsite", label: "On-site" },
];
const MODES: { id: ApplyMode; label: string; body: string }[] = [
  { id: "review", label: "Review", body: "Prepares the resume and answers, then waits for your approval." },
  { id: "dry_run", label: "Dry run", body: "Does everything except press submit. Good for testing." },
  { id: "auto", label: "Auto", body: "Submits without asking, within your daily limits." },
];
const WEIGHT_LABELS: Record<string, string> = {
  skills: "Skills",
  title: "Title",
  experience: "Experience",
  location: "Location",
  salary: "Salary",
};

const num = (v: string) => (v === "" ? null : Number(v));

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="grid gap-4 border-t border-line pt-4 sm:grid-cols-2">
      <legend className="float-left mb-1 w-full text-sm font-semibold text-ink sm:col-span-2">{title}</legend>
      {children}
    </fieldset>
  );
}

export function SearchProfileForm({
  initial,
  onDone,
}: {
  initial?: SearchProfile;
  onDone: () => void;
}) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const { data: prefs } = usePreferences();
  const { data: roleResumes } = useRoleResumes();
  const [p, setP] = useState<SearchProfileInput>(() => {
    if (!initial) return EMPTY_PROFILE;
    // Copy only the editable fields (drops id/created_at/updated_at).
    const editable = {} as Record<string, unknown>;
    for (const k of Object.keys(EMPTY_PROFILE)) editable[k] = initial[k as keyof SearchProfileInput];
    return editable as unknown as SearchProfileInput;
  });
  const [confirmAuto, setConfirmAuto] = useState(initial?.mode === "auto");
  // Set once the profile exists, so a retry after a failed resume upload updates it instead of
  // creating it again.
  const [savedId, setSavedId] = useState(initial?.id);
  const [resumeFile, setResumeFile] = useState<File | null>(null);
  const [removeResume, setRemoveResume] = useState(false);
  const currentResume = roleResumes?.find((r) => r.search_profile_id === savedId);
  const [error, setError] = useState<string>();
  const set = <K extends keyof SearchProfileInput>(k: K, v: SearchProfileInput[K]) => setP((s) => ({ ...s, [k]: v }));
  const toggle = <T extends string>(list: T[], item: T) => (list.includes(item) ? list.filter((x) => x !== item) : [...list, item]);

  const save = useMutation({
    mutationFn: async () => {
      const body = { ...p, confirm_auto: p.mode === "auto" ? confirmAuto : false };
      const saved = savedId
        ? await api<SearchProfile>(`/search-profiles/${savedId}`, { method: "PUT", body: json(body) })
        : await api<SearchProfile>("/search-profiles", { method: "POST", body: json(body) });
      setSavedId(saved.id);
      qc.invalidateQueries({ queryKey: ["search-profiles"] });
      try {
        if (resumeFile) {
          const fd = new FormData();
          fd.append("file", resumeFile);
          await api(`/search-profiles/${saved.id}/resume`, { method: "PUT", body: fd });
          setResumeFile(null);
        } else if (removeResume) {
          await api(`/search-profiles/${saved.id}/resume`, { method: "DELETE" });
          setRemoveResume(false);
        }
      } catch (e) {
        const why = e instanceof ApiError ? e.message : "Try again.";
        throw new ApiError(0, `The profile was saved, but not its resume: ${why}`);
      } finally {
        qc.invalidateQueries({ queryKey: ["role-resumes"] });
      }
    },
    onSuccess: () => onDone(),
    onError: (e) => setError(e instanceof ApiError ? e.message : "Couldn't save the search profile."),
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(undefined);
    if (p.mode === "auto" && !confirmAuto) {
      setError("Confirm that Auto mode may submit applications without your review.");
      return;
    }
    save.mutate();
  }

  const autoLocked = !me?.tos_ack_at;

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-5 rounded-lg border border-line bg-surface p-5">
      <div className="grid gap-4 sm:grid-cols-[1fr_auto] sm:items-end">
        <Field label="Profile name" hint='For example "AI Engineer - Bengaluru".'>
          {(id) => <Input id={id} required maxLength={120} value={p.name} onChange={(e) => set("name", e.target.value)} />}
        </Field>
        <Checkbox label="Active" checked={p.is_active} onChange={(v) => set("is_active", v)} />
      </div>

      <Group title="What you're looking for">
        <Field label="Job titles" hint="Press Enter after each title.">
          {(id) => <TagInput id={id} value={p.titles} onChange={(v) => set("titles", v)} placeholder="AI Engineer" />}
        </Field>
        <Field label="Search keywords">
          {(id) => <TagInput id={id} value={p.keywords} onChange={(v) => set("keywords", v)} placeholder="LLM, RAG" />}
        </Field>
        <Field label="Must-have skills" hint="Jobs that need none of these score low.">
          {(id) => <TagInput id={id} value={p.must_have_skills} onChange={(v) => set("must_have_skills", v)} />}
        </Field>
        <Field label="Nice-to-have skills">
          {(id) => <TagInput id={id} value={p.nice_skills} onChange={(v) => set("nice_skills", v)} />}
        </Field>
      </Group>

      <Group title="Resume for this kind of role">
        <div className="flex flex-col gap-2 sm:col-span-2">
          <RoleResumePicker
            profileId={savedId}
            current={currentResume}
            file={resumeFile}
            remove={removeResume}
            onFile={setResumeFile}
            onRemove={setRemoveResume}
          />
          <p className="text-xs text-muted">
            {prefs?.tailor_resumes === false
              ? "Tailored resumes are off, so matched jobs get whichever of your search profiles' resumes fits the job best, sent exactly as uploaded."
              : "Used when tailored resumes are switched off in Preferences: each matched job then gets whichever of these fits it best."}{" "}
            PDF, DOCX or TXT, up to 10 MB.
          </p>
        </div>
      </Group>

      <Group title="Where">
        <Field label="Locations">
          {(id) => <TagInput id={id} value={p.locations} onChange={(v) => set("locations", v)} placeholder="Bengaluru" />}
        </Field>
        <div className="flex flex-col gap-1.5">
          <span className="text-sm font-medium">Work mode</span>
          <div className="flex flex-wrap gap-4 pt-1.5">
            {WORK_MODES.map((m) => (
              <Checkbox key={m.id} label={m.label} checked={p.work_modes.includes(m.id)} onChange={() => set("work_modes", toggle(p.work_modes, m.id))} />
            ))}
          </div>
          <p className="text-xs text-muted">Leave all unchecked to accept any.</p>
        </div>
      </Group>

      <Group title="Freshness and competition">
        <Field label="Posted within (hours)" hint="Older posts are skipped. Default 24.">
          {(id) => (
            <Input id={id} type="number" min={1} max={720} required value={p.max_post_age_hours}
              onChange={(e) => set("max_post_age_hours", Number(e.target.value))} />
          )}
        </Field>
        <Field label="Maximum applicants" hint="Checked again just before applying. Default 10.">
          {(id) => (
            <Input id={id} type="number" min={1} max={1000} required value={p.max_applicants}
              onChange={(e) => set("max_applicants", Number(e.target.value))} />
          )}
        </Field>
        <Field
          label="When the applicant count isn't shown"
          hint="Indeed usually hides it. Allowed jobs rank below ones with a confirmed low count."
          className="sm:col-span-2"
        >
          {(id) => (
            <Select id={id} value={p.unknown_applicants_policy}
              onChange={(e) => set("unknown_applicants_policy", e.target.value as "allow" | "deny")}>
              <option value="allow">Allow the job</option>
              <option value="deny">Skip the job</option>
            </Select>
          )}
        </Field>
      </Group>

      <Group title="Experience and salary">
        <div className="grid grid-cols-2 gap-3">
          <Field label="Min years">
            {(id) => <Input id={id} type="number" min={0} max={60} step="0.5" value={p.exp_min ?? ""} onChange={(e) => set("exp_min", num(e.target.value))} />}
          </Field>
          <Field label="Max years">
            {(id) => <Input id={id} type="number" min={0} max={60} step="0.5" value={p.exp_max ?? ""} onChange={(e) => set("exp_max", num(e.target.value))} />}
          </Field>
        </div>
        <div className="grid grid-cols-[1fr_1fr_5rem] gap-3">
          <Field label="Min salary">
            {(id) => <Input id={id} type="number" min={0} value={p.salary_min ?? ""} onChange={(e) => set("salary_min", num(e.target.value))} />}
          </Field>
          <Field label="Max salary">
            {(id) => <Input id={id} type="number" min={0} value={p.salary_max ?? ""} onChange={(e) => set("salary_max", num(e.target.value))} />}
          </Field>
          <Field label="Currency">
            {(id) => <Input id={id} maxLength={3} value={p.currency} onChange={(e) => set("currency", e.target.value.toUpperCase())} />}
          </Field>
        </div>
      </Group>

      <Group title="Platforms and companies">
        <div className="flex flex-col gap-1.5 sm:col-span-2">
          <span className="text-sm font-medium">Search on</span>
          <div className="flex flex-wrap gap-4 pt-1">
            {PLATFORMS.map((pl) => (
              <Checkbox key={pl.id} label={pl.label} checked={p.platforms.includes(pl.id)} onChange={() => set("platforms", toggle(p.platforms, pl.id))} />
            ))}
          </div>
          <p className="text-xs text-muted">
            The agent also needs the platform connected and switched on in the Overview. Career sites, once switched on,
            are searched for every profile; companies on your never-apply list are skipped.
          </p>
        </div>
        <Field label="Never apply to">
          {(id) => <TagInput id={id} value={p.company_blacklist} onChange={(v) => set("company_blacklist", v)} placeholder="Company name" />}
        </Field>
        <Field label="Only apply to" hint="Leave empty to allow every company.">
          {(id) => <TagInput id={id} value={p.company_whitelist} onChange={(v) => set("company_whitelist", v)} />}
        </Field>
        <div className="sm:col-span-2">
          <Checkbox
            label="On Naukri, swap my profile resume to the tailored one before applying"
            hint="Naukri always sends the resume on your profile. Recruiters browsing your profile will see the latest tailored version."
            checked={p.naukri_swap_profile_resume}
            onChange={(v) => set("naukri_swap_profile_resume", v)}
          />
        </div>
      </Group>

      <Group title="Scoring">
        <Field label="Minimum match score (0-100)" hint="Jobs below this are skipped.">
          {(id) => (
            <Input id={id} type="number" min={0} max={100} value={p.score_threshold}
              onChange={(e) => set("score_threshold", Number(e.target.value))} />
          )}
        </Field>
        <div className="flex flex-col gap-1.5">
          <span className="text-sm font-medium">Weights</span>
          <div className="grid grid-cols-5 gap-2">
            {Object.keys(WEIGHT_LABELS).map((k) => (
              <label key={k} className="flex flex-col gap-1 text-xs text-muted">
                {WEIGHT_LABELS[k]}
                <Input type="number" min={0} max={100} value={p.scoring_weights[k] ?? 0}
                  onChange={(e) => set("scoring_weights", { ...p.scoring_weights, [k]: Number(e.target.value) })} />
              </label>
            ))}
          </div>
        </div>
      </Group>

      <fieldset className="border-t border-line pt-4">
        <legend className="mb-2 text-sm font-semibold">How to apply</legend>
        <div className="grid gap-2 sm:grid-cols-3">
          {MODES.map((m) => {
            const disabled = m.id === "auto" && autoLocked;
            return (
              <label
                key={m.id}
                className={cn(
                  "flex cursor-pointer flex-col gap-1 rounded border p-3",
                  p.mode === m.id ? (m.id === "auto" ? "border-amber bg-amber-soft" : "border-navy bg-navy-soft") : "border-line",
                  disabled && "cursor-not-allowed opacity-50",
                )}
              >
                <span className="flex items-center gap-2 text-sm font-medium">
                  <input type="radio" name="mode" value={m.id} disabled={disabled} checked={p.mode === m.id}
                    onChange={() => set("mode", m.id)} className="accent-[var(--navy)]" />
                  {m.label}
                </span>
                <span className="text-xs text-muted">{disabled ? "Review the automation warning first." : m.body}</span>
              </label>
            );
          })}
        </div>
        {p.mode === "auto" && (
          <div className="mt-3">
            <Checkbox
              label="I understand Auto mode submits applications without my review"
              hint="Resumes that fail the truthfulness check still come to you for review."
              checked={confirmAuto}
              onChange={setConfirmAuto}
            />
          </div>
        )}
      </fieldset>

      <ErrorText>{error}</ErrorText>
      <div className="flex gap-2">
        <Button type="submit" disabled={save.isPending}>
          {savedId ? "Save changes" : "Create search profile"}
        </Button>
        <Button type="button" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
