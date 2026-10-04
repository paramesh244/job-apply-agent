"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useId, useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Checkbox, ErrorText, Field, Input, Textarea } from "@/components/ui/form";
import { TagInput } from "@/components/ui/tag-input";
import { api, ApiError, json } from "@/lib/api";
import type { Bullet, MasterProfileData, Profile } from "@/lib/types";

/**
 * Edits the structured master profile. Item IDs are kept in state and sent back unchanged so
 * tailored resumes can keep citing them; new items get IDs on the server.
 */
export function ProfileEditor({
  profile,
  onSaved,
  onCancel,
}: {
  profile: Profile;
  onSaved?: (p: Profile) => void;
  onCancel?: () => void;
}) {
  const qc = useQueryClient();
  const [d, setD] = useState<MasterProfileData>(profile.data);
  const [error, setError] = useState<string>();
  const [saved, setSaved] = useState(false);

  const save = useMutation({
    mutationFn: () => api<Profile>("/profile", { method: "PUT", body: json(d) }),
    onSuccess: (p) => {
      setError(undefined);
      setSaved(true);
      setD(p.data);
      qc.setQueryData(["profile"], p);
      qc.invalidateQueries({ queryKey: ["profile-versions"] });
      qc.invalidateQueries({ queryKey: ["answer-suggestions"] });
      onSaved?.(p);
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : "Couldn't save the profile."),
  });

  const update = (fn: (draft: MasterProfileData) => void) => {
    setSaved(false);
    setD((prev) => {
      const next = structuredClone(prev);
      fn(next);
      return next;
    });
  };

  return (
    <div className="flex flex-col gap-6">
      <Block title="Contact">
        <div className="grid gap-3 sm:grid-cols-2">
          {(["name", "email", "phone", "location"] as const).map((k) => (
            <Field key={k} label={k[0]!.toUpperCase() + k.slice(1)}>
              {(id) => (
                <Input id={id} value={d.contact[k] ?? ""} onChange={(e) => update((x) => void (x.contact[k] = e.target.value || null))} />
              )}
            </Field>
          ))}
        </div>
        <Field label="Summary" className="mt-3">
          {(id) => <Textarea id={id} rows={3} value={d.summary ?? ""} onChange={(e) => update((x) => void (x.summary = e.target.value || null))} />}
        </Field>
        <Field label="Total years of experience" className="mt-3 max-w-[12rem]">
          {(id) => (
            <Input
              id={id}
              type="number"
              min={0}
              max={60}
              step={0.5}
              value={d.total_years_experience ?? ""}
              onChange={(e) => update((x) => void (x.total_years_experience = e.target.value === "" ? null : Number(e.target.value)))}
            />
          )}
        </Field>
        <div className="mt-3 flex flex-col gap-2">
          <span className="text-sm font-medium">Links</span>
          {d.contact.links.map((link, i) => (
            <div key={i} className="flex gap-2">
              <Input
                aria-label={`Link ${i + 1} label`}
                className="w-36 shrink-0"
                placeholder="LinkedIn"
                value={link.label}
                onChange={(e) => update((x) => void (x.contact.links[i]!.label = e.target.value))}
              />
              <Input
                aria-label={`Link ${i + 1} URL`}
                type="url"
                placeholder="https://"
                value={link.url}
                onChange={(e) => update((x) => void (x.contact.links[i]!.url = e.target.value))}
              />
              <Button type="button" size="icon" variant="ghost" aria-label={`Remove link ${link.label || i + 1}`} onClick={() => update((x) => void x.contact.links.splice(i, 1))}>
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            </div>
          ))}
          <div>
            <Button type="button" size="sm" variant="ghost" onClick={() => update((x) => void x.contact.links.push({ label: "", url: "" }))}>
              <Plus className="h-3.5 w-3.5" /> Add link
            </Button>
          </div>
        </div>
      </Block>

      <Block title="Skills" hint="Tailored resumes can only use skills listed here or named in your experience.">
        <TagInput
          value={d.skills.map((s) => s.name)}
          onChange={(names) =>
            update((x) => {
              const prev = new Map(x.skills.map((s) => [s.name, s]));
              x.skills = names.map((n) => prev.get(n) ?? { name: n, category: null });
            })
          }
        />
      </Block>

      <Block
        title="Experience"
        action={
          <AddButton onClick={() => update((x) => void x.experience.push({ company: "", title: "", current: false, bullets: [], skills: [] }))}>
            Add role
          </AddButton>
        }
      >
        <div className="flex flex-col gap-4">
          {d.experience.map((exp, i) => (
            <Item key={exp.id ?? `new-${i}`} onRemove={() => update((x) => void x.experience.splice(i, 1))} label={`${exp.title || "Role"} at ${exp.company || "company"}`}>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Title">{(id) => <Input id={id} required value={exp.title} onChange={(e) => update((x) => void (x.experience[i]!.title = e.target.value))} />}</Field>
                <Field label="Company">{(id) => <Input id={id} required value={exp.company} onChange={(e) => update((x) => void (x.experience[i]!.company = e.target.value))} />}</Field>
                <Field label="Location">{(id) => <Input id={id} value={exp.location ?? ""} onChange={(e) => update((x) => void (x.experience[i]!.location = e.target.value || null))} />}</Field>
                <div className="hidden sm:block" aria-hidden />
                <Field label="Start" hint="YYYY-MM">{(id) => <Input id={id} value={exp.start ?? ""} onChange={(e) => update((x) => void (x.experience[i]!.start = e.target.value || null))} />}</Field>
                <Field label="End" hint="YYYY-MM, blank if current">
                  {(id) => <Input id={id} disabled={exp.current} value={exp.end ?? ""} onChange={(e) => update((x) => void (x.experience[i]!.end = e.target.value || null))} />}
                </Field>
              </div>
              <div className="mt-3">
                <Checkbox label="I currently work here" checked={exp.current} onChange={(v) => update((x) => void (x.experience[i]!.current = v))} />
              </div>
              <Description bullets={exp.bullets} onChange={(b) => update((x) => void (x.experience[i]!.bullets = b))} />
              <Field label="Technologies used" className="mt-3">
                {(id) => <TagInput id={id} value={exp.skills} onChange={(v) => update((x) => void (x.experience[i]!.skills = v))} placeholder="Add a technology" />}
              </Field>
            </Item>
          ))}
        </div>
      </Block>

      <Block title="Projects" action={<AddButton onClick={() => update((x) => void x.projects.push({ name: "", bullets: [], skills: [] }))}>Add project</AddButton>}>
        <div className="flex flex-col gap-4">
          {d.projects.map((p, i) => (
            <Item key={p.id ?? `new-${i}`} onRemove={() => update((x) => void x.projects.splice(i, 1))} label={p.name || "Project"}>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Name">{(id) => <Input id={id} required value={p.name} onChange={(e) => update((x) => void (x.projects[i]!.name = e.target.value))} />}</Field>
                <Field label="Link">{(id) => <Input id={id} type="url" value={p.url ?? ""} onChange={(e) => update((x) => void (x.projects[i]!.url = e.target.value || null))} />}</Field>
              </div>
              <Description bullets={p.bullets} onChange={(b) => update((x) => void (x.projects[i]!.bullets = b))} />
              <Field label="Technologies used" className="mt-3">
                {(id) => <TagInput id={id} value={p.skills} onChange={(v) => update((x) => void (x.projects[i]!.skills = v))} placeholder="Add a technology" />}
              </Field>
            </Item>
          ))}
        </div>
      </Block>

      <Block title="Education" action={<AddButton onClick={() => update((x) => void x.education.push({ institution: "" }))}>Add education</AddButton>}>
        <div className="flex flex-col gap-4">
          {d.education.map((ed, i) => (
            <Item key={ed.id ?? `new-${i}`} onRemove={() => update((x) => void x.education.splice(i, 1))} label={ed.institution || "Education"}>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Institution">{(id) => <Input id={id} required value={ed.institution} onChange={(e) => update((x) => void (x.education[i]!.institution = e.target.value))} />}</Field>
                <Field label="Degree">{(id) => <Input id={id} value={ed.degree ?? ""} onChange={(e) => update((x) => void (x.education[i]!.degree = e.target.value || null))} />}</Field>
                <Field label="Field of study">{(id) => <Input id={id} value={ed.field ?? ""} onChange={(e) => update((x) => void (x.education[i]!.field = e.target.value || null))} />}</Field>
                <Field label="Started" hint="YYYY or YYYY-MM">{(id) => <Input id={id} value={ed.start ?? ""} onChange={(e) => update((x) => void (x.education[i]!.start = e.target.value || null))} />}</Field>
                <Field label="Graduated" hint="YYYY or YYYY-MM">{(id) => <Input id={id} value={ed.end ?? ""} onChange={(e) => update((x) => void (x.education[i]!.end = e.target.value || null))} />}</Field>
                <Field label="Grade" hint="For example CGPA 8.7/10 or 82%">{(id) => <Input id={id} value={ed.grade ?? ""} onChange={(e) => update((x) => void (x.education[i]!.grade = e.target.value || null))} />}</Field>
              </div>
            </Item>
          ))}
        </div>
      </Block>

      <Block title="Certifications" action={<AddButton onClick={() => update((x) => void x.certifications.push({ name: "" }))}>Add certification</AddButton>}>
        <div className="flex flex-col gap-4">
          {d.certifications.map((c, i) => (
            <Item key={c.id ?? `new-${i}`} onRemove={() => update((x) => void x.certifications.splice(i, 1))} label={c.name || "Certification"}>
              <div className="grid gap-3 sm:grid-cols-3">
                <Field label="Name">{(id) => <Input id={id} required value={c.name} onChange={(e) => update((x) => void (x.certifications[i]!.name = e.target.value))} />}</Field>
                <Field label="Issued by">{(id) => <Input id={id} value={c.issuer ?? ""} onChange={(e) => update((x) => void (x.certifications[i]!.issuer = e.target.value || null))} />}</Field>
                <Field label="Date" hint="YYYY or YYYY-MM">{(id) => <Input id={id} value={c.date ?? ""} onChange={(e) => update((x) => void (x.certifications[i]!.date = e.target.value || null))} />}</Field>
              </div>
            </Item>
          ))}
          {!d.certifications.length && <p className="text-sm text-muted">None listed.</p>}
        </div>
      </Block>

      <div className="sticky bottom-0 -mx-1 flex items-center gap-3 border-t border-line bg-paper/95 px-1 py-3 backdrop-blur">
        <Button onClick={() => save.mutate()} disabled={save.isPending}>
          Save as new version
        </Button>
        {onCancel && (
          <Button variant="secondary" onClick={onCancel} disabled={save.isPending}>
            Cancel
          </Button>
        )}
        {saved && <span className="text-sm text-ok">Saved</span>}
        <ErrorText>{error}</ErrorText>
      </div>
    </div>
  );
}

function Block({ title, hint, action, children }: { title: string; hint?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <fieldset>
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <legend className="text-base font-semibold">{title}</legend>
        {action}
      </div>
      {hint && <p className="-mt-1 mb-2 text-xs text-muted">{hint}</p>}
      {children}
    </fieldset>
  );
}

function Item({ label, onRemove, children }: { label: string; onRemove: () => void; children: ReactNode }) {
  return (
    <div className="rounded-lg border border-line bg-surface p-4">
      <div className="mb-3 flex justify-end">
        <Button type="button" size="sm" variant="ghost" onClick={onRemove} aria-label={`Remove ${label}`}>
          <Trash2 className="h-3.5 w-3.5" /> Remove
        </Button>
      </div>
      {children}
    </div>
  );
}

function AddButton({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <Button type="button" size="sm" variant="secondary" onClick={onClick}>
      <Plus className="h-3.5 w-3.5" /> {children}
    </Button>
  );
}

/**
 * One text box for a role's or project's achievements, one per line. Each line is still stored as
 * its own bullet: a line whose text is unchanged keeps its ID, so tailored resumes can keep citing
 * it; new or edited lines get fresh IDs when saved.
 */
function Description({ bullets, onChange }: { bullets: Bullet[]; onChange: (b: Bullet[]) => void }) {
  // Local text so blank lines survive while typing; bullets are derived from it.
  const [text, setText] = useState(() => bullets.map((b) => b.text).join("\n"));
  const id = useId();

  const change = (value: string) => {
    setText(value);
    const unused = [...bullets];
    const next = value
      .split("\n")
      .map((line) => line.replace(/^\s*[•●▪◦‣·*-]\s*/, "").trim()) // a pasted "• " marker isn't part of the text
      .filter(Boolean)
      .map((line) => {
        const i = unused.findIndex((b) => b.text === line);
        return i >= 0 ? unused.splice(i, 1)[0]! : { text: line };
      });
    onChange(next);
  };

  return (
    <div className="mt-3 flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-medium">
        Description
      </label>
      <Textarea
        id={id}
        value={text}
        onChange={(e) => change(e.target.value)}
        rows={Math.max(4, text.split("\n").length + 1)}
        className="leading-relaxed [field-sizing:content]"
        placeholder="One achievement per line, for example: Cut API response time by 40% by adding Redis caching."
      />
      <p className="text-xs text-muted">One achievement per line. Each line becomes a bullet point on your resume.</p>
    </div>
  );
}
