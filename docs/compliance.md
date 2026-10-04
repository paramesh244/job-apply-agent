# Compliance and safety guardrails

## Platform terms of service

LinkedIn, Naukri and Indeed restrict automated access in their terms of service. Automated activity can
get an account rate-limited, restricted or suspended. JobPilot reduces this risk but cannot remove it.
Every user must acknowledge this warning in the dashboard (Preferences, then Automation warning) before
Auto mode can be selected. The acknowledgement is stored with a timestamp and written to the audit log.

## What JobPilot will not do

- **No CAPTCHA solving.** A CAPTCHA, unexpected login, OTP or 2FA prompt stops the application, takes a
  screenshot, marks the job "Needs attention" and notifies you.
- **No evasion.** No proxies, fingerprint spoofing or stealth plugins are used to hide automation.
- **No fake profiles.** It only uses sessions you capture yourself by logging in.
- **No fabricated resume content.** Tailored resumes can only reorder and reword facts from your master
  profile. Employers, titles, dates, degrees and institutions are copied by code, never written by the
  model. Every rewritten bullet must cite its source items and is checked against them. Bullets that
  fail the check are reverted to your original wording, and the resume is sent to Review.
- **No guessing on sensitive questions.** Salary, legal, visa, disability and unusual screening
  questions are answered from your saved answers or sent to you. They are never improvised.
- **No unapproved outreach.** Recruiter messages are drafts only and are never sent automatically.

## Conservative defaults

| Setting | Default |
|---|---|
| Apply mode for new search profiles | Review (Auto needs a ToS acknowledgement plus explicit confirmation) |
| Naukri limits | 15 per day, 4 per hour |
| LinkedIn limits | 8 per day, 3 per hour |
| Indeed limits | 10 per day, 3 per hour |
| Foundit and Instahyre limits | 10 per day, 3 per hour |
| Wellfound limits | 8 per day, 2 per hour |
| Platforms the agent uses | none until you connect one and switch it on in the Overview |
| Pause between applications | random, 3 to 8 minutes |
| Discovery frequency | every 60 minutes inside your run window |
| Job freshness / competition | posted under 24 hours ago, at most 10 applicants |
| Repeated failures | the platform pauses after 3 consecutive failures |

## Data protection

- Platform sessions, OAuth tokens and notification credentials are encrypted with a per-user data key
  (AES-256-GCM). That key is itself encrypted with `JOBPILOT_MASTER_KEY` from the environment.
- Passwords for job platforms are never stored. You log in yourself (in a sign-in window on your own
  computer, or in your browser before exporting cookies) and only that platform's session is kept.
- Logs and the audit trail pass through a scrubber that redacts passwords, tokens, cookies, API keys and
  session state. Answer values such as expected CTC are never written to the audit log.
- Each user's files live under `users/<id>/` in storage and are served only through short-lived signed
  links that also check the signed-in user.
