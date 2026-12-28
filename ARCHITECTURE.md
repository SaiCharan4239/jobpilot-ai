# Architecture

Sections marked **planned** describe later phases and do not exist in the code yet.

## Overview

```
Browser ── Next.js (port 3000) ── /api/* ──> FastAPI (port 8000) ── PostgreSQL
                                                   ├── Redis (rate limits)
                                                   ├── File storage (disk or S3)
                                                   ├── Email (SMTP or Resend)
                                                   └── Claude API (resume reading)
planned: Celery workers and Beat ── PostgreSQL, Redis, ATS job boards, Playwright
```

The browser talks to one origin. Next.js forwards `/api/*`, so the session cookie is first-party and
no API key or address reaches frontend code.

## Folders

```
backend/
  app/core/        settings, database, encryption, passwords, rate limits
  app/models/      SQLAlchemy tables
  app/schemas/     Pydantic input and output
  app/services/    business logic: auth, profile, resume/, email/, storage, account
  app/api/         HTTP routes, kept thin
  alembic/         migrations
  tests/           run against real PostgreSQL and Redis
frontend/
  src/app/(auth)/  sign-up, login, verification, password reset
  src/app/(app)/   dashboard, profile, resumes, preferences, settings
  src/components/  shared editors; ui/ holds shadcn-style primitives on Radix
  src/lib/         API client; schema.ts is generated from docs/openapi.json
  e2e/             Playwright tests
planned: backend/app/connectors (ATS), app/ai (matching, tailoring), app/worker (Celery), app/agent
```

## Decisions

**Sessions.** Login creates a random token in an HttpOnly, SameSite=Lax cookie. The database holds
only its SHA-256 digest, so sessions can be listed and revoked, and a database leak does not expose
them. Writes also need a matching `Origin`. Passwords are hashed with Argon2id.

**Email confirmation asks for the password.** Otherwise someone could sign up with another person's
address and have that person activate the attacker's password by clicking the link. Sign-up, reset
and resend answer the same way whether or not an address is registered.

**Encryption.** Profile documents, profile versions, resume content and files are encrypted by the
application with Fernet before they are stored. Several keys can be active, for rotation. Job
preferences are plain columns, because the scheduler has to filter on them.

**Profile versions.** Every change writes an immutable snapshot of profile and preferences. Edits
carry the version they started from; a stale one gets 409 instead of overwriting newer data. Restoring
copies an old version forward. Applications (**planned**) will reference a snapshot and a resume
version, so history stays as it was when submitted.

**Resume versions.** An upload or an edit adds a version. Uploaded files are never modified, and are
deleted only with the resume or the account.

**Nothing invented.** The resume is the source of truth. Claude returns schema-constrained output,
then `services/resume/grounding.py` checks each value against the text of the file. Names, employers,
titles, dates, skills and qualifications that do not occur in it are removed and listed as warnings.
Without a key, or if Claude is unavailable, the rule-based reader runs and the result says so.

**Untrusted text.** Resume text is passed to Claude as data, in a request without tools. Combined with
the grounding check, instructions hidden in a file cannot add content or trigger actions. Job pages
(**planned**) get the same treatment, and submission approval will be enforced in the backend, not by
a prompt.

**Isolation.** Every query is filtered by the owner. A record that belongs to someone else returns
404. `tests/test_isolation.py` covers each resume route with a second user, and checks that every
route outside sign-up and login refuses anonymous requests.

**Resume reading runs as an in-process background task.** If the server restarts midway, the version
stays pending and can be retried after 10 minutes. This moves to Celery in Phase 5.

## Database

Built in Phase 1:

| Table | Key columns and rules |
|---|---|
| `users` | unique lowercase `email`, `password_hash`, `email_verified_at` |
| `user_sessions` | `user_id`, unique `token_digest`, `expires_at` |
| `email_tokens` | `user_id`, `purpose`, unique `token_digest`, `expires_at`; single use |
| `user_profiles` | one per user, `version_no`, encrypted `document` |
| `user_preferences` | one per user; roles, companies, countries, salary and so on |
| `user_profile_versions` | unique (`user_id`, `version_no`), encrypted snapshots, `changed_sections` |
| `resumes` | `user_id`, `title`, `is_primary` (at most one per user, by partial unique index) |
| `resume_versions` | unique (`resume_id`, `version_no`), `source`, file details, encrypted `content` |
| `audit_logs` | `action`, `details`; no personal content; `user_id` is cleared on account deletion |

Primary keys are UUIDs. All other user-owned rows are deleted with the user by foreign keys.

**Planned**, one migration per phase:

| Phase | Tables | Main relationships |
|---|---|---|
| 2 | `companies`, `company_sources`, `user_companies`, `jobs`, `discovery_runs` | jobs are global and unique per (`source_id`, `external_id`); `user_companies` holds who follows what |
| 3 | `job_matches`, `visa_evidence` | matches are unique per (`user_id`, `job_id`, `profile_version_id`); evidence belongs to a company, and optionally to one job, which keeps the two levels apart |
| 5 | `schedules`, `notifications`, `email_preferences`, `email_templates`, `email_schedules`, `email_delivery_logs` | delivery logs have a unique idempotency key |
| 6 | `applications`, `application_answers`, `approvals` | applications reference job, profile version and resume version; an approval stores a hash of exactly what was approved |
| 7 | `application_events` | append-only status history |

pgvector is included in the Docker image; its columns arrive with matching in Phase 3.

## API

Phase 1 routes, all under `/api` (details in `docs/openapi.json`):

| Area | Routes |
|---|---|
| Auth | `POST /auth/register`, `/resend-verification`, `/verify-email`, `/login`, `/logout`, `/forgot-password`, `/reset-password`, `/change-password`; `GET /auth/me`, `/auth/sessions`; `DELETE /auth/sessions/{id}` |
| Profile | `GET` and `PATCH /profile`; `GET /profile/versions`, `/profile/versions/{n}`; `POST /profile/versions/{n}/restore` |
| Resumes | `GET` and `POST /resumes`; `GET`, `PATCH` and `DELETE /resumes/{id}`; `POST /resumes/{id}/file`; `PUT /resumes/{id}/content`; `GET /resumes/{id}/versions/{n}`; `POST .../parse`, `.../apply-to-profile`; `GET .../download?format=original\|pdf\|docx` |
| Account | `GET /account/export`; `POST /account/delete` |

**Planned** areas: `/companies`, `/jobs`, `/matches`, `/schedules`, `/notifications`,
`/email-preferences`, `/applications`, `/answers`, `/approvals`, `/analytics`.

## External services

| Service | Needed for | Credentials | Status |
|---|---|---|---|
| Claude API | Resume reading, and later matching and writing | `ANTHROPIC_API_KEY` | Built, optional |
| SMTP, including SES and SendGrid | Email | `SMTP_*` | Built |
| Resend | Email | `RESEND_API_KEY` | Built |
| S3 or compatible | Files | `S3_*`, `AWS_*` | Built, optional |
| Public ATS job boards | Discovery, Phase 2 | To be confirmed per platform | Planned |
| Embedding model | Semantic matching, Phase 3 | To be chosen | Planned |
| Government sponsor registers | Visa evidence, Phase 3 | None expected | Planned |
