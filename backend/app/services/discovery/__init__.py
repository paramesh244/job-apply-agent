"""Job discovery and matching (Phase 2).

Flow for each (search profile, platform) run:
  search the platform -> normalize and dedupe into `jobs` / `job_postings` -> one `applications` row
  per new job -> cheap filters (age, companies, location, experience) -> fetch the job page
  (applicants, description) -> applicant and must-have filters -> offline JD skill reading -> score.

Nothing here applies to jobs: Phase 2 ends at `matched` / `skipped` / `filtered_out`.
"""
