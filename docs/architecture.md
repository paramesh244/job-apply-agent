# JobPilot architecture

This is the approved design. Sections marked with a phase are implemented in that phase.

## Stack decisions

| Area | Spec | Proposal | Reason |
|---|---|---|---|
| Queue | Celery + Redis | **Postgres `tasks` table** (`FOR UPDATE SKIP LOCKED`), leases, backoff, `dead` status as the dead-letter queue | Playwright browser contexts belong in a long-lived async process. Celery's prefork model fights that. One fewer service, and the queue state can be queried for the dashboard. |
| Orchestration | LangGraph | **Explicit state machine** on `applications.status` plus task handlers | The pipeline is linear with one human gate (Review), which is just a status. Easier to test, resume, and audit. The LLM provider interface stays model-agnostic. |
| Realtime | WS/SSE | **SSE** fed by Postgres `LISTEN/NOTIFY` | No Redis pub/sub needed. |
| DB | Postgres + SQLite dev | **Postgres only** (`pgvector/pgvector:pg16` image) | The queue and NOTIFY depend on Postgres, and pgvector holds the title/skill embeddings. |
| Embeddings | unspecified | **fastembed** (`BAAI/bge-small-en-v1.5`, ONNX, CPU) | Anthropic has no embeddings API. This runs locally, is small, and needs no torch. |
| PDF | WeasyPrint / Playwright | **Playwright `page.pdf()`** | Chromium is already installed for automation, so no pango/cairo system dependencies. DOCX comes from `python-docx`. |
| Storage | FS / S3 | **S3-compatible** (MinIO in Compose) behind a `Storage` interface with a local-FS fallback | Hosted and multi-user, with signed URLs for the PDF preview. |
| Discovery | APIs, else Playwright | **LinkedIn: Playwright search in your session with the native 24h and under-10-applicants filters.** Naukri and Indeed: **python-jobspy** (public guest endpoints, no login), with a Playwright fallback per platform. Phase 5 adds a **job-alert email ingestion** source through Gmail. | None of the three has a public job-search API for individuals. Alert emails are the most ToS-friendly feed. (Naukri support in JobSpy will be checked when implementing. If it's missing, we use the Playwright scraper.) |
| Python tooling | none | `uv`, `ruff`, `mypy`, `pytest` | |

**LLM layer:** an `LLMProvider` protocol with an `AnthropicProvider` implementation (official `anthropic` SDK).
- Structured output uses `client.messages.parse()` with Pydantic models.
- The stable system prompt and master-profile JSON go first with `cache_control`, so the profile prefix is cached across every JD for a user.
- Code checks `stop_reason` (refusal, max_tokens) before reading output.
- The model is set per task in config (`LLM_MODEL_DEFAULT=claude-opus-5-5`). Per-task overrides such as `LLM_MODEL_JD_EXTRACT` let you switch bulk JD extraction to `claude-haiku-4-5` if you want lower cost.
- Every call writes an `llm_calls` row with tokens (including cache reads/writes) and USD cost from a price table in config.
- Each user has a monthly budget cap. The platform API key comes from env.

**Remote login (hosted VPS):**
- "Connect Naukri" opens a **login viewer** in the dashboard. The worker runs headed Chromium under Xvfb in its own browser context, streams frames to a `<canvas>` over a WebSocket using CDP `Page.startScreencast`, and sends your mouse and keyboard input back through CDP `Input.*`.
- When you click "Done", the worker saves `context.storage_state()`, encrypts it, and destroys the context.
- Each login is a separate context, so users are isolated. Fallback: upload a storage-state/cookies JSON. The browser extension comes later.
- **Honest risk note:** sessions reused from a datacenter IP are more likely to be flagged than ones from your home connection. The worker is a stand-alone pull-based process, so a later "self-hosted runner" mode can run it on your own machine against the hosted API. We will not use proxies or fingerprint spoofing to evade detection.

---

## System overview

```mermaid
flowchart LR
  subgraph Browser
    UI[Next.js dashboard]
  end
  UI -- REST/JSON + JWT cookie --> API[FastAPI API]
  UI -- SSE logs/status --> API
  UI -- WS login viewer --> API
  API <--> PG[(Postgres + pgvector<br/>data, tasks queue, events)]
  API -- presigned URLs --> S3[(MinIO / S3<br/>resumes, screenshots)]
  W[Worker: asyncio<br/>APScheduler + task loop<br/>Playwright pool] <--> PG
  W --> S3
  W -- LLMProvider --> ANT[Anthropic API]
  W -- Playwright --> SITES[Naukri / LinkedIn / Indeed / career sites]
  W -- jobspy / RSS --> SITES
  W --> NOTIF[Email / Telegram / Slack]
  W -- read-only --> GMAIL[Gmail API]
  PG -- LISTEN/NOTIFY --> API
  API -. WS relay (CDP screencast) .- W
```

**Pipeline (one `applications` row per user × job):**

```
discover (sorted by date, ≤24h) ─▶ normalize+dedupe ─▶ age<24h ─▶ cheap hard filters
  ─▶ applicant-count fetch (detail page) ─▶ applicants ≤ max ─┬─▶ filtered_out
                                              └─▶ JD extract (LLM, cached per job) ─▶ score
…approved ─▶ RE-CHECK age + applicants ─┬─ over limit ─▶ stale (not applied)
                                        └─ ok ─▶ applying
```

```
(full flow)
discover ─▶ normalize+dedupe ─▶ hard filters ─┬─▶ filtered_out
                                              └─▶ JD extract (LLM, cached per job) ─▶ score
score < threshold ─▶ skipped
score ≥ threshold ─▶ matched ─▶ tailor resume ─▶ validate ─┬─ fail ─▶ needs_attention
                                                           └─ pass ─▶ answers prepared
mode=review ─▶ pending_review ─(approve/edit)─▶ approved ─┐
mode=auto   ─────────────────────────────────▶ approved ─┤
mode=dry_run ─▶ dry_run_complete (no submit)              │
approved ─▶ limits/window check ─▶ applying ─▶ applied | needs_attention | failed
applied ─▶ (Gmail / manual) interview | rejected | offer
```

### 2a. Freshness and applicant-count rules
Both are per search profile: `max_post_age_hours` (default **24**) and `max_applicants` (default **10**).

- **Where the data comes from:**
  - **LinkedIn uses its own search filters** in the logged-in session: "Past 24 hours" (`f_TPR=r86400`) and "Under 10 applicants" (`f_JIYN=true`), sorted by date (`sortBy=DD`). The exact URL params will be checked at implementation and kept in `selectors/linkedin.yaml` so they're easy to patch. This runs as a Playwright search inside your session rather than through JobSpy's guest endpoint, which may not support the applicant filter. The re-check still runs before submit.
  - Naukri and Indeed queries use date sort and the "last 24h" filter (`jobAge=1`, JobSpy `hours_old=24`).
  - Listings rarely show applicant counts, so the worker fetches the job **detail page or endpoint**, but only for jobs that passed every cheaper filter. This saves requests and keeps us inside the rate limits.
  - Naukri shows an exact "Applicants: N".
  - LinkedIn shows exact counts or buckets ("Be among the first 25 applicants", "Over 100 applicants").
  - Indeed usually shows **no count**.
- **Parsing.** Relative dates ("Just now", "5 hours ago", "1 day ago") become an age range. A job passes only if its **minimum age is under 24h**, so "1 day ago" is excluded. Applicant counts are stored as `[lower, upper]`. An exact count N becomes [N, N].
- **Ambiguous cases** (configurable per search profile):
  - LinkedIn's "Under 10 applicants" filter counts as `[0, 9]`. A job passes the re-check if its exact count (when shown) is ≤ max, or if it still matches the under-10 filter.
  - `unknown_applicants_policy`: **`allow`** (default, your choice, so Indeed jobs aren't excluded) or `deny`. Jobs with an unknown count are ranked below jobs with a confirmed low count.
- **Re-check before submit.** Applicant counts grow fast, so the worker re-fetches age and count right before applying. Jobs over the limit become **`stale`**. This matters most in Review mode: the review queue shows each job's age, its current applicant count, and a "window closing" badge, and approving triggers the same re-check.
- **Priority and frequency.** Apply tasks are ordered by fewest applicants, then newest posting. Discovery runs **every 60 minutes** by default within your run windows (instead of every 2 hours), because a 24-hour window needs faster polling. Rate limits still apply.
- **Analytics.** `applicants_at_submit` is stored on each application, so you can see response rate by applicant-count band and tune the threshold with real data.

**Worker internals**
- **APScheduler ticks every minute.** For each user with `engine_state=running` inside their run window, it enqueues `discover(search_profile, platform)` at the configured frequency, plus apply tasks under the limits. It also schedules follow-up reminders, the Gmail poll, and selector health checks.
- **Task loop.** Claims a task with SKIP LOCKED and a lease. Retries use exponential backoff with jitter until `max_attempts`, then the task becomes `dead` (the dead-letter queue, visible in the UI with a retry button). Expired leases are reclaimed after a crash, so work resumes after a restart.
- **Browser pool.** One persistent context per (user, platform), guarded by a Postgres advisory lock so one account never runs two concurrent sessions.
- **Limits.** Per-platform max per hour and per day, plus a randomized cooldown, calculated from `applications.submitted_at`. A circuit breaker pauses a platform after N consecutive failures and sends a notification.
- **Idempotency.**
  - `UNIQUE(user_id, job_id)` on applications.
  - A `submit_intent` event is written before clicking Submit. If the worker crashes after that point, the job becomes `needs_attention: verify` and is never retried blindly.
  - Each flow checks the page for an "already applied" marker before acting.
- **Guards.** CAPTCHA iframes/text, OTP/2FA pages, login redirects, and missing selectors all stop the flow: take a screenshot, set `needs_attention`, notify. We never attempt to solve a CAPTCHA.

**Phase 2 as built (differences from the plan above):**
- **LinkedIn is searched through its public, logged-out job pages**, not the user's session, so discovery can't get the account flagged. The logged-out search ignores the "under 10 applicants" filter, so the count is read from each job's page (`num-applicants__caption`) instead. The session is kept for applying (Phase 4).
- **Naukri and Indeed use JobSpy** as planned. Naukri's job endpoint gives an exact `applyCount`. Indeed shows no applicant counts (the `unknown_applicants_policy` decides), and its 24-hour filter isn't reliable, so every source goes through JobPilot's own age filter.
- **Job descriptions are read offline** (`app/services/discovery/jd.py`): a skill vocabulary plus "Requirements" / "Good to have" headings, instead of an LLM call. It's free and fast. An LLM extractor can be added behind the same `JDAnalysis` result later.
- **Title similarity is lexical** (token overlap with synonyms such as developer = engineer, back end = backend), not embeddings. `jobs.title_embedding` is unused for now.
- **The scheduler is a once-a-minute loop inside the worker**, not APScheduler. Workers write a heartbeat row (`worker_heartbeats`) so the dashboard can say when none is running.
- Foundit, Instahyre and Wellfound can be connected and switched on, but the agent can't search them yet.

**Naukri-specific finding:** Naukri's "Apply" button submits the resume **attached to your profile**, not one uploaded per application. To use a tailored resume, the Naukri flow will (1) upload the tailored PDF as the profile resume, (2) apply, and (3) record which resume version was active at submit time. Applies run one at a time per user, under a lock. An optional setting restores the master resume afterwards. This is visible to recruiters who browse your profile, so it can be turned off per search profile (then it applies with whatever profile resume is current). LinkedIn and Indeed accept a resume upload per application.

**Tailored resume generation and validation (no fabrication):**
1. The master profile is parsed into JSON where every item has a stable ID (`exp_2`, `exp_2.b3`, `proj_1`, `skill:python`).
2. The LLM returns a **plan**, not a free-text resume: section and item order, the selected skill IDs, and rewritten bullets that each cite `source_ids`. **Employer names, titles, dates, degrees, and institutions are not in the output schema.** Code copies them from the master profile, so they can't be fabricated.
3. Deterministic checks:
   - Every skill must be in the master skills or appear in master bullets (with alias normalization).
   - Every number, %, or currency value, and every proper-noun or tech token in a bullet, must appear in its cited sources.
4. An LLM judge does one batched entailment check per bullet against its sources. Any unsupported bullet is **reverted to the original master bullet**.
5. The validation report is stored. If anything failed or was reverted, the resume is sent to Review even in Auto mode, with the problems flagged.
6. Rendering: Jinja2 single-column ATS template → HTML → PDF (Playwright), plus DOCX. Two diffs are stored: a structural diff (reordered or dropped items) and a word-level diff of bullets.

**Scoring (0-100, weights configurable per search profile):**
- Hard filters run first, with no LLM, in this order: **posted <24h**, blacklist/whitelist, location/work mode, experience range, already applied, then **applicants ≤ max** (last, because it needs a detail-page fetch).
- Skills 40: coverage of the JD's required skills (2× weight) and nice-to-have skills (1×), alias-normalized.
- Title similarity 20: highest embedding cosine against your target titles.
- Experience fit 15: piecewise.
- Location 15.
- Salary 10: neutral when the job doesn't list a salary.
- The stored explanation is built from the score components, so it costs nothing extra in LLM calls. The default threshold is 65.

**Screening answers:**
1. Look up the answer bank (normalized question → fuzzy match → typed answer).
2. If there's no match, the LLM answers from the profile and gives a confidence score.
3. Low confidence, or any sensitive category (salary, legal, visa, disability, criminal history, unusual), sets the job to `needs_user_input`.
4. When you answer, it is saved back to the answer bank.

---
