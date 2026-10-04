# Database schema

The source of truth is `backend/app/models/`. Migrations live in `backend/alembic/versions/`.

## Entity relationships

```mermaid
erDiagram
  users ||--o{ master_profiles : has
  users ||--o{ search_profiles : has
  users ||--o{ answer_bank : has
  users ||--o{ platform_sessions : has
  users ||--|| engine_state : has
  users ||--|| engine_settings : has
  users ||--o{ applications : has
  users ||--o{ tasks : owns
  users ||--o{ llm_calls : incurs
  users ||--o{ notification_channels : has
  users ||--o{ email_messages : receives
  jobs ||--o{ job_postings : "seen as"
  jobs ||--o| jd_extractions : has
  jobs ||--o{ applications : targets
  search_profiles ||--o{ applications : matched_by
  applications ||--o{ resume_versions : uses
  applications ||--o{ application_answers : has
  applications ||--o{ artifacts : has
  applications ||--o{ events : timeline
  applications ||--o{ generated_docs : has
  applications ||--o{ reminders : has
  master_profiles ||--o{ resume_versions : "derived from"
  resume_templates ||--o{ resume_versions : renders
```

| Table | Key columns |
|---|---|
| `users` | id, email (unique), password_hash (argon2), role, wrapped_dek (per-user data key encrypted by a master key from env), monthly_llm_budget_usd, tos_ack_at, created_at |
| `master_profiles` | id, user_id, version, source_file_key, parsed (JSONB with stable item IDs), is_current, created_at |
| `skill_aliases` | alias (pk), canonical. Global, seeded. |
| `search_profiles` | id, user_id, name, is_active, titles[], keywords[], must_have_skills[], nice_skills[], locations[], work_modes[], exp_min/max, salary_min/max, currency, job_types[], platforms[], company_blacklist[], company_whitelist[], **max_post_age_hours (24), max_applicants (10), unknown_applicants_policy (allow)**, score_threshold, scoring_weights JSONB, **mode (review default)**, resume_template_id, naukri_swap_profile_resume bool |
| `answer_bank` | id, user_id, key, question_patterns[], answer, answer_type, is_sensitive, source (user/learned), updated_at |
| `platform_sessions` | id, user_id, platform, storage_state_enc (bytea), status (connected/expired/needs_login), captured_at, last_verified_at. UNIQUE(user_id, platform) |
| `jobs` | id (global, shared across users), dedupe_key, title, company, company_norm, location, work_mode, salary_min/max/currency, description, skills[], experience_min/max, employment_type, posted_at, first_seen_at, title_embedding vector(384) |
| `job_postings` | id, job_id, platform, external_id, source_url, apply_url, apply_type (easy/external), posted_age_min_h, posted_age_max_h, posted_text, **applicants_lower, applicants_upper, applicants_text, applicants_checked_at**, raw JSONB, scraped_at. UNIQUE(platform, external_id) |
| `posting_snapshots` | id, posting_id, checked_at, applicants_lower/upper, still_open. Applicant-count history, used for the re-check and for growth analytics. |
| `jd_extractions` | job_id (pk), required_skills[], nice_skills[], min_years, responsibilities[], seniority, model, created_at |
| `applications` | id, user_id, job_id, search_profile_id, posting_id, status (enum), mode, score, score_breakdown JSONB, explanation, filter_reason, resume_version_id, needs_attention_reason, submitted_at, **applicants_at_submit**, outcome, last_status_at. **UNIQUE(user_id, job_id)** |
| `resume_versions` | id, user_id, application_id NULL, master_profile_id, parent_id, kind (master/tailored/edited), content JSONB, plan JSONB, pdf_key, docx_key, diff JSONB, validation_report JSONB, validation_status, template_id, variant_label (for A/B), content_hash, created_at |
| `resume_templates` | id, name, template_path, is_default |
| `application_answers` | id, application_id, question, field_type, options JSONB, answer, source (bank/llm/user), confidence, needs_input |
| `artifacts` | id, application_id, kind (pre_submit/post_submit/confirmation/error/html), storage_key, created_at |
| `events` | id, user_id, application_id NULL, task_id NULL, type, actor (agent/user/system), message, data JSONB, created_at. **Serves as the audit trail, the job timeline, and the live log source.** Secrets are scrubbed before writing. |
| `tasks` | id, user_id, kind, payload JSONB, status (queued/running/succeeded/failed/dead), priority, run_after, attempts, max_attempts, last_error, locked_by, lease_until, dedupe_key UNIQUE NULL, created_at |
| `engine_state` | user_id pk, state (running/paused/stopped), reason, current_action, updated_at |
| `engine_settings` | user_id pk, timezone, run_windows JSONB, discover_every_min, platforms JSONB `{naukri:{enabled,max_hour,max_day,cooldown_s:[min,max]}}`, failure_pause_after |
| `llm_calls` | id, user_id, application_id NULL, purpose, model, input/output/cache_read/cache_write tokens, cost_usd, latency_ms, created_at |
| `notification_channels` | id, user_id, type, config_enc, events[] |
| `email_messages` | id, user_id, gmail_id UNIQUE, from, subject, received_at, classification, confidence, application_id NULL |
| `oauth_tokens` | user_id, provider, token_enc, scopes |
| `generated_docs` | id, application_id, kind (cover_letter/outreach/interview_prep), content, status (draft/approved/sent) |
| `reminders` | id, application_id, due_at, done_at |

Encryption: AES-GCM using each user's data key (envelope encryption). The master key comes from `JOBPILOT_MASTER_KEY` in the environment. Encrypted values never reach logs or API responses.

---
