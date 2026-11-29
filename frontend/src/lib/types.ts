// Mirrors backend/app/schemas. Regenerate full types later with `npm run gen:api`.

export type ApplyMode = "auto" | "review" | "dry_run";
export type WorkMode = "remote" | "hybrid" | "onsite";

export interface User {
  id: string;
  email: string;
  full_name: string | null;
  role: "user" | "admin";
  tos_ack_at: string | null;
  monthly_llm_budget_usd: number;
  created_at: string;
}

export interface Usage {
  month_spend_usd: number;
  monthly_budget_usd: number;
  calls_this_month: number;
}

export interface Link {
  label: string;
  url: string;
}
export interface Bullet {
  id?: string | null;
  text: string;
}
export interface Experience {
  id?: string | null;
  company: string;
  title: string;
  location?: string | null;
  start?: string | null;
  end?: string | null;
  current: boolean;
  bullets: Bullet[];
  skills: string[];
}
export interface Project {
  id?: string | null;
  name: string;
  url?: string | null;
  bullets: Bullet[];
  skills: string[];
}
export interface Education {
  id?: string | null;
  institution: string;
  degree?: string | null;
  field?: string | null;
  start?: string | null;
  end?: string | null;
  grade?: string | null;
}
export interface Certification {
  id?: string | null;
  name: string;
  issuer?: string | null;
  date?: string | null;
}
export interface Skill {
  id?: string | null;
  name: string;
  category?: string | null;
}
export interface MasterProfileData {
  contact: { name?: string | null; email?: string | null; phone?: string | null; location?: string | null; links: Link[] };
  summary: string | null;
  skills: Skill[];
  experience: Experience[];
  projects: Project[];
  education: Education[];
  certifications: Certification[];
  total_years_experience: number | null;
}
export interface Profile {
  id: string;
  version: number;
  source_filename: string | null;
  created_at: string;
  data: MasterProfileData;
  /** Only on the upload response: how the file was read. */
  read_with?: "ai" | "offline" | null;
}
export interface ProfileVersion {
  id: string;
  version: number;
  source_filename: string | null;
  is_current: boolean;
  created_at: string;
}

export interface SearchProfileInput {
  name: string;
  is_active: boolean;
  titles: string[];
  keywords: string[];
  must_have_skills: string[];
  nice_skills: string[];
  locations: string[];
  work_modes: WorkMode[];
  job_types: string[];
  platforms: string[];
  company_blacklist: string[];
  company_whitelist: string[];
  exp_min: number | null;
  exp_max: number | null;
  salary_min: number | null;
  salary_max: number | null;
  currency: string;
  max_post_age_hours: number;
  max_applicants: number;
  unknown_applicants_policy: "allow" | "deny";
  score_threshold: number;
  scoring_weights: Record<string, number>;
  mode: ApplyMode;
  naukri_swap_profile_resume: boolean;
  confirm_auto?: boolean;
}
export interface SearchProfile extends SearchProfileInput {
  id: string;
  created_at: string;
  updated_at: string;
}
/** The resume uploaded on a search profile, sent as is when tailoring is off. */
export interface RoleResume {
  id: string;
  search_profile_id: string;
  filename: string;
  skills: string[];
  created_at: string;
}
export interface Preferences {
  tailor_resumes: boolean;
}

export type AnswerType = "text" | "number" | "boolean" | "choice" | "url";
export interface AnswerInput {
  key: string;
  label: string;
  question_patterns: string[];
  answer: string;
  answer_type: AnswerType;
  is_sensitive: boolean;
}
export interface Answer extends AnswerInput {
  id: string;
  source: string;
  updated_at: string;
}
export interface AnswerTemplate {
  key: string;
  label: string;
  answer_type: AnswerType;
  is_sensitive: boolean;
  question_patterns: string[];
}

export interface EventItem {
  id: number;
  type: string;
  level: string;
  actor: "agent" | "user" | "system";
  message: string;
  data: Record<string, unknown>;
  application_id: string | null;
  created_at: string;
}

export type ConnectionStatus = "not_connected" | "connected" | "expired" | "needs_login";
export interface PlatformItem {
  id: string;
  label: string;
  domain: string;
  status: ConnectionStatus;
  captured_at: string | null;
  last_verified_at: string | null;
  /** The agent only searches and applies on platforms that are switched on. */
  enabled: boolean;
  max_hour: number;
  max_day: number;
  login_window_open: boolean;
  /** The agent can search this platform (LinkedIn, Naukri, Indeed, Career sites so far). */
  searchable: boolean;
  /** Career sites are public: nothing to connect, switching them on is enough. */
  needs_session: boolean;
}
export interface PlatformsResponse {
  login_window_available: boolean;
  /** Career sites: whether an AI web search (OpenAI) is configured to find companies' job pages. */
  career_web_search: boolean;
  platforms: PlatformItem[];
}

/** A value for a common question read from the master profile; saved only when the user confirms. */
export interface AnswerSuggestion {
  key: string;
  answer: string;
  source: string;
}

export type AgentState = "running" | "paused" | "stopped";
export interface AgentProblem {
  key: string;
  message: string;
  href: string;
}
export interface Agent {
  state: AgentState;
  reason: string | null;
  current_action: string | null;
  updated_at: string | null;
  worker_online: boolean;
  in_run_window: boolean;
  problems: AgentProblem[];
  queue: Record<"queued" | "running" | "succeeded" | "failed" | "dead" | "cancelled", number>;
  searching: string[];
  last_search_at: string | null;
  discover_every_min: number;
  timezone: string;
  window_start: string;
  window_end: string;
  window_days: number[];
}
export interface AgentSettings {
  discover_every_min: number;
  timezone: string;
  window_start: string;
  window_end: string;
  window_days: number[];
}

export type JobStatus = "matched" | "skipped" | "filtered_out" | "discovered" | "needs_attention";
export interface JobItem {
  id: string;
  status: JobStatus | string;
  score: number | null;
  title: string;
  company: string;
  location: string | null;
  work_mode: string | null;
  platform: string;
  url: string;
  posted_text: string | null;
  age_hours: number | null;
  applicants_text: string | null;
  applicants_lower: number | null;
  applicants_upper: number | null;
  filter_reason: string | null;
  search_profile: string | null;
  found_at: string;
  /** The tailored resume's check result, once one has been made. */
  resume_status: ValidationStatus | null;
}
export interface JobsResponse {
  items: JobItem[];
  total: number;
  counts: Partial<Record<JobStatus, number>>;
}
export interface ScorePart {
  points: number;
  max: number;
  note: string;
}
export interface JobDetail extends JobItem {
  description: string | null;
  employment_type: string | null;
  experience_min: number | null;
  experience_max: number | null;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string | null;
  score_breakdown: Record<string, ScorePart | Record<string, unknown>>;
  explanation: string | null;
  required_skills: string[];
  nice_skills: string[];
  your_skills: string[];
  postings: { platform: string; url: string; apply_url: string | null; posted_text: string | null; applicants_text: string | null; applicants_checked_at: string | null }[];
  timeline: EventItem[];
}

// ---------- tailored resumes ----------

/** passed: every claim checked. fixed: some rewordings were put back or dropped. failed: needs you. */
export type ValidationStatus = "passed" | "fixed" | "failed";
/** original: your wording. rewritten: reworded and checked. reverted: a rewording failed, so yours is used. */
export type BulletStatus = "original" | "rewritten" | "reverted";
export interface TBullet {
  text: string;
  source_ids: string[];
  status: BulletStatus;
}
export interface TailoredResumeContent {
  contact: MasterProfileData["contact"];
  summary: string | null;
  summary_status: BulletStatus | null;
  section_order: string[];
  skills: { name: string; category: string | null }[];
  experience: { id: string; company: string; title: string; location: string | null; start: string | null; end: string | null; current: boolean; bullets: TBullet[] }[];
  projects: { id: string; name: string; url: string | null; bullets: TBullet[] }[];
  education: Education[];
  certifications: Certification[];
}
export type DiffOp = ["equal" | "delete" | "insert", string];
export interface ResumeDiff {
  sections: { master: string[]; tailored: string[] };
  items: {
    kind: "experience" | "projects";
    id: string;
    label: string;
    change: "kept" | "moved" | "left_out";
    bullets_left_out: string[];
    reordered: boolean;
  }[];
  bullets: { item_id: string; label: string; status: BulletStatus; text: string; sources: string[]; ops: DiffOp[] }[];
  skills: { kept: string[]; added_from_bullets: string[]; left_out: string[] };
  summary: { status: string; ops: DiffOp[] } | null;
}
export interface ValidationIssue {
  item_id: string;
  where: string;
  proposed: string;
  problems: string[];
  action: "reverted" | "dropped" | "removed";
  replacement: string[];
}
export interface ValidationCounts {
  bullets: number;
  rewritten: number;
  original: number;
  reverted: number;
  dropped: number;
  skills_removed: number;
}
export interface ValidationReport {
  status: ValidationStatus;
  method: "ai" | "offline";
  judge: "ran" | "unavailable" | "not_needed";
  counts: ValidationCounts;
  issues: ValidationIssue[];
  notes: string[];
  final_check: string[];
}
export interface ResumeVersion {
  id: string;
  application_id: string | null;
  parent_id: string | null;
  kind: string;
  created_at: string;
  master_version: number | null;
  validation_status: ValidationStatus;
  content: TailoredResumeContent;
  plan: { method: "ai" | "offline"; model: string | null; focus: string | null };
  diff: ResumeDiff;
  validation_report: ValidationReport;
}
/** With tailoring off: the uploaded resume a job uses. All null means the master resume as uploaded. */
export interface ChosenResume {
  id: string | null;
  filename: string | null;
  search_profile_id: string | null;
  search_profile: string | null;
  reason: string | null;
}
export interface JobResume {
  /** The user's switch: tailored resumes, or their uploaded role resumes. */
  tailoring: boolean;
  chosen: ChosenResume | null;
  resume: ResumeVersion | null;
  /** Tailoring is queued or running. */
  pending: boolean;
  /** Why the last attempt gave up. */
  error: string | null;
  can_generate: boolean;
  reason: string | null;
  worker_online: boolean;
}
export interface TailoredItem {
  id: string;
  application_id: string;
  job_title: string;
  company: string;
  validation_status: ValidationStatus;
  method: "ai" | "offline";
  counts: Partial<ValidationCounts>;
  created_at: string;
}
