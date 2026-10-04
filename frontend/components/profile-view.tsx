import { ExternalLink, Mail, MapPin, Phone } from "lucide-react";
import type { ReactNode } from "react";

import type { Bullet, MasterProfileData } from "@/lib/types";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-02" -> "Feb 2026", "2020" -> "2020". Anything else is shown as typed. */
function fmtDate(d: string | null | undefined) {
  if (!d) return "";
  const m = /^(\d{4})-(\d{1,2})$/.exec(d);
  return m ? `${MONTHS[Number(m[2]) - 1] ?? m[2]} ${m[1]}` : d;
}

function dateRange(start?: string | null, end?: string | null, current?: boolean) {
  const from = fmtDate(start);
  const to = current ? "Present" : fmtDate(end);
  return from && to ? `${from} – ${to}` : from || to;
}

function hostOf(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** True when nothing has been filled in, e.g. a profile created from an unreadable file. */
export function isProfileEmpty(d: MasterProfileData) {
  return (
    !d.contact.name &&
    !d.contact.email &&
    !d.summary &&
    !d.skills.length &&
    !d.experience.length &&
    !d.projects.length &&
    !d.education.length
  );
}

/** Read-only master profile, laid out like a resume. */
export function ProfileView({ data: d }: { data: MasterProfileData }) {
  const c = d.contact;
  const headline = d.experience.find((e) => e.current)?.title ?? d.experience[0]?.title;

  // Skills grouped by the category they were listed under in the resume.
  const groups = new Map<string, string[]>();
  for (const s of d.skills) {
    const key = s.category || "";
    groups.set(key, [...(groups.get(key) ?? []), s.name]);
  }

  return (
    <article className="overflow-hidden rounded-lg border border-line bg-surface">
      <header className="border-b border-line px-6 py-5">
        <h2 className="text-xl font-bold tracking-tight">{c.name || "Your name"}</h2>
        {(headline || d.total_years_experience != null) && (
          <p className="mt-0.5 text-base text-muted">
            {headline}
            {headline && d.total_years_experience != null && " · "}
            {d.total_years_experience != null && `${d.total_years_experience} years of experience`}
          </p>
        )}
        <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5 text-sm text-muted">
          {c.location && (
            <li className="flex items-center gap-1.5">
              <MapPin className="h-3.5 w-3.5" aria-hidden /> {c.location}
            </li>
          )}
          {c.email && (
            <li className="flex items-center gap-1.5">
              <Mail className="h-3.5 w-3.5" aria-hidden /> {c.email}
            </li>
          )}
          {c.phone && (
            <li className="flex items-center gap-1.5">
              <Phone className="h-3.5 w-3.5" aria-hidden /> {c.phone}
            </li>
          )}
          {c.links
            .filter((l) => l.url)
            .map((l) => (
              <li key={l.url}>
                <a
                  href={l.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-1.5 font-medium text-navy hover:underline"
                >
                  <ExternalLink className="h-3.5 w-3.5" aria-hidden /> {l.label || hostOf(l.url)}
                </a>
              </li>
            ))}
        </ul>
      </header>

      <div className="grid lg:grid-cols-[minmax(0,1fr)_300px]">
        <div className="flex flex-col gap-7 px-6 py-6">
          {d.summary && (
            <Part title="Summary">
              <p className="max-w-3xl text-base leading-relaxed">{d.summary}</p>
            </Part>
          )}

          {d.experience.length > 0 && (
            <Part title="Experience">
              <ol className="flex flex-col gap-6">
                {d.experience.map((e, i) => (
                  <li key={e.id ?? i}>
                    <div className="flex flex-wrap items-baseline justify-between gap-x-4">
                      <h4 className="text-base font-semibold">{e.title || "Role"}</h4>
                      <span className="text-sm text-muted">{dateRange(e.start, e.end, e.current)}</span>
                    </div>
                    <p className="text-sm text-muted">{[e.company, e.location].filter(Boolean).join(" · ")}</p>
                    <Points bullets={e.bullets} />
                    <Chips items={e.skills} />
                  </li>
                ))}
              </ol>
            </Part>
          )}

          {d.projects.length > 0 && (
            <Part title="Projects">
              <ol className="flex flex-col gap-6">
                {d.projects.map((p, i) => (
                  <li key={p.id ?? i}>
                    <h4 className="flex items-center gap-2 text-base font-semibold">
                      {p.name || "Project"}
                      {p.url && (
                        <a
                          href={p.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          aria-label={`Open ${p.name || "project"}`}
                          className="text-navy"
                        >
                          <ExternalLink className="h-3.5 w-3.5" />
                        </a>
                      )}
                    </h4>
                    <Points bullets={p.bullets} />
                    <Chips items={p.skills} />
                  </li>
                ))}
              </ol>
            </Part>
          )}
        </div>

        <aside className="flex flex-col gap-7 border-t border-line bg-paper/60 px-6 py-6 lg:border-l lg:border-t-0">
          {d.skills.length > 0 && (
            <Part title="Skills">
              <div className="flex flex-col gap-3">
                {[...groups].map(([category, names]) => (
                  <div key={category}>
                    {category && <p className="mb-1 text-xs font-medium text-muted">{category}</p>}
                    <Chips items={names} tight />
                  </div>
                ))}
              </div>
            </Part>
          )}

          {d.education.length > 0 && (
            <Part title="Education">
              <ol className="flex flex-col gap-4">
                {d.education.map((ed, i) => (
                  <li key={ed.id ?? i} className="text-sm">
                    <p className="font-semibold">{[ed.degree, ed.field].filter(Boolean).join(", ") || ed.institution}</p>
                    {ed.degree && <p className="text-muted">{ed.institution}</p>}
                    <p className="text-muted">
                      {[dateRange(ed.start, ed.end), ed.grade].filter(Boolean).join(" · ")}
                    </p>
                  </li>
                ))}
              </ol>
            </Part>
          )}

          {d.certifications.length > 0 && (
            <Part title="Certifications">
              <ol className="flex flex-col gap-3">
                {d.certifications.map((cert, i) => (
                  <li key={cert.id ?? i} className="text-sm">
                    <p className="font-semibold">{cert.name}</p>
                    <p className="text-muted">{[cert.issuer, fmtDate(cert.date)].filter(Boolean).join(" · ")}</p>
                  </li>
                ))}
              </ol>
            </Part>
          )}
        </aside>
      </div>
    </article>
  );
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-muted">{title}</h3>
      {children}
    </section>
  );
}

function Points({ bullets }: { bullets: Bullet[] }) {
  if (!bullets.length) return null;
  return (
    <ul className="mt-2 flex list-disc flex-col gap-1 pl-5 text-sm leading-relaxed marker:text-muted">
      {bullets.map((b, i) => (
        <li key={b.id ?? i}>{b.text}</li>
      ))}
    </ul>
  );
}

function Chips({ items, tight = false }: { items: string[]; tight?: boolean }) {
  if (!items.length) return null;
  return (
    <ul className={`flex flex-wrap gap-1.5 ${tight ? "" : "mt-2.5"}`}>
      {items.map((s) => (
        <li key={s} className="rounded-sm bg-navy-soft px-1.5 py-0.5 text-xs font-medium text-navy">
          {s}
        </li>
      ))}
    </ul>
  );
}
