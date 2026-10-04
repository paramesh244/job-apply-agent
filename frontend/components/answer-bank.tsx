"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/form";
import { Badge } from "@/components/ui/misc";
import { api, ApiError, json } from "@/lib/api";
import type { Answer, AnswerInput, AnswerSuggestion, AnswerTemplate } from "@/lib/types";

function toInput(template: AnswerTemplate, answer: string, saved?: Answer): AnswerInput {
  return {
    key: template.key,
    label: template.label,
    question_patterns: saved?.question_patterns ?? template.question_patterns,
    answer: answer.trim(),
    answer_type: template.answer_type,
    is_sensitive: template.is_sensitive,
  };
}

/**
 * One row per common question. An unanswered question the resume does answer starts filled in with
 * that value, marked as not saved yet; a saved answer is never replaced without the user's say-so.
 */
function AnswerRow({
  template,
  saved,
  suggestion,
}: {
  template: AnswerTemplate;
  saved?: Answer;
  suggestion?: AnswerSuggestion;
}) {
  const qc = useQueryClient();
  const [value, setValue] = useState(saved?.answer ?? suggestion?.answer ?? "");
  const [error, setError] = useState<string>();
  const dirty = value.trim() !== (saved?.answer ?? "");

  const save = useMutation({
    mutationFn: () => {
      const body = toInput(template, value, saved);
      return saved
        ? api<Answer>(`/answers/${saved.id}`, { method: "PUT", body: json(body) })
        : api<Answer>("/answers", { method: "POST", body: json(body) });
    },
    onSuccess: () => {
      setError(undefined);
      qc.invalidateQueries({ queryKey: ["answers"] });
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : "Couldn't save"),
  });

  const remove = useMutation({
    mutationFn: () => api(`/answers/${saved!.id}`, { method: "DELETE" }),
    onSuccess: () => {
      setValue("");
      qc.invalidateQueries({ queryKey: ["answers"] });
    },
  });

  const id = `answer-${template.key}`;
  return (
    <div className="grid gap-2 px-4 py-3 sm:grid-cols-[14rem_1fr_auto] sm:items-center">
      <label htmlFor={id} className="text-sm font-medium">
        {template.label}
        {template.is_sensitive && (
          <Badge tone="amber" className="ml-2" >
            asks you if unsure
          </Badge>
        )}
      </label>
      <div>
        {template.answer_type === "boolean" ? (
          <Select id={id} value={value} onChange={(e) => setValue(e.target.value)}>
            <option value="">Not set</option>
            <option value="Yes">Yes</option>
            <option value="No">No</option>
          </Select>
        ) : (
          <Input
            id={id}
            value={value}
            inputMode={template.answer_type === "number" ? "decimal" : undefined}
            type={template.answer_type === "url" ? "url" : "text"}
            placeholder={template.answer_type === "url" ? "https://" : ""}
            onChange={(e) => setValue(e.target.value)}
          />
        )}
        {suggestion && !saved && value.trim() === suggestion.answer && (
          <p className="mt-1 text-xs text-navy">From your resume ({suggestion.source.toLowerCase()}). Not saved yet.</p>
        )}
        {suggestion && saved && saved.answer !== suggestion.answer && value.trim() !== suggestion.answer && (
          <p className="mt-1 text-xs text-muted">
            Your resume says &ldquo;{suggestion.answer}&rdquo;.{" "}
            <button type="button" className="font-medium text-navy hover:underline" onClick={() => setValue(suggestion.answer)}>
              Use this
            </button>
          </p>
        )}
        {error && <p className="mt-1 text-xs text-bad">{error}</p>}
      </div>
      <div className="flex gap-1.5">
        <Button size="sm" variant="secondary" disabled={!dirty || !value.trim() || save.isPending} onClick={() => save.mutate()}>
          Save
        </Button>
        {saved && (
          <Button size="sm" variant="ghost" onClick={() => remove.mutate()} disabled={remove.isPending}>
            Clear
          </Button>
        )}
      </div>
    </div>
  );
}

/** Saves every unanswered question that the resume answers, in one go. */
function SaveAllFromResume({ pending }: { pending: { template: AnswerTemplate; suggestion: AnswerSuggestion }[] }) {
  const qc = useQueryClient();
  const [error, setError] = useState<string>();
  const saveAll = useMutation({
    mutationFn: async () => {
      const results = await Promise.allSettled(
        pending.map(({ template, suggestion }) =>
          api<Answer>("/answers", { method: "POST", body: json(toInput(template, suggestion.answer)) }),
        ),
      );
      const failed = results.filter((r) => r.status === "rejected").length;
      if (failed) throw new Error(`${failed} of ${results.length} couldn't be saved. Check those rows and save them one by one.`);
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ["answers"] }),
    onSuccess: () => setError(undefined),
    onError: (e) => setError(e.message),
  });
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line bg-navy-soft px-4 py-3 text-sm">
      <span>
        {pending.length === 1 ? "1 answer is" : `${pending.length} answers are`} filled in from your resume but not saved
        yet.
      </span>
      <Button size="sm" onClick={() => saveAll.mutate()} disabled={saveAll.isPending}>
        Save all from resume
      </Button>
      {error && <span className="w-full text-xs text-bad">{error}</span>}
    </div>
  );
}

export function AnswerBank() {
  const templates = useQuery({ queryKey: ["answer-templates"], queryFn: () => api<AnswerTemplate[]>("/answers/templates") });
  const answers = useQuery({ queryKey: ["answers"], queryFn: () => api<Answer[]>("/answers") });
  const suggestions = useQuery({
    queryKey: ["answer-suggestions"],
    queryFn: () => api<AnswerSuggestion[]>("/answers/suggestions"),
  });
  // Wait for suggestions too: each row's starting value depends on them.
  if (!templates.data || !answers.data || !suggestions.data) return null;

  const byKey = new Map(answers.data.map((a) => [a.key, a]));
  const suggested = new Map(suggestions.data.map((s) => [s.key, s]));
  const learned = answers.data.filter((a) => !templates.data.some((t) => t.key === a.key));
  const pending = templates.data.flatMap((template) => {
    const suggestion = suggested.get(template.key);
    return suggestion && !byKey.has(template.key) ? [{ template, suggestion }] : [];
  });

  return (
    <div className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-surface">
      {pending.length > 0 && <SaveAllFromResume pending={pending} />}
      {templates.data.map((t) => (
        <AnswerRow key={t.key} template={t} saved={byKey.get(t.key)} suggestion={suggested.get(t.key)} />
      ))}
      {learned.map((a) => (
        <AnswerRow
          key={a.key}
          template={{ key: a.key, label: a.label, answer_type: a.answer_type, is_sensitive: a.is_sensitive, question_patterns: a.question_patterns }}
          saved={a}
        />
      ))}
    </div>
  );
}
