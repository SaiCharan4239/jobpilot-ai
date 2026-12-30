# Architecture

Sections marked **planned** describe later phases and do not exist in the code yet.

## Overview

```
Browser ── Next.js (port 3000) ── /api/* ──> FastAPI (port 8000) ── PostgreSQL
                                                   ├── Redis (rate limits, queue)
                                                   ├── File storage (disk or S3)
                                                   ├── Email (Resend, SES, SendGrid or SMTP)
                                                   ├── Claude API (reading, reviews, wording of resumes)
                                                   ├── Public job boards (Greenhouse, Lever, ...)
                                                   ├── Government sponsor registers (GB, NL)
                                                   └── Embedding model (runs in the API process)
Celery Beat ── every minute ──> Redis ──> Celery worker ── the same services as the API
planned: Playwright in the worker
```

The browser talks to one origin. Next.js forwards `/api/*`, so the session cookie is first-party and
no API key or address reaches frontend code.

## Folders

```
backend/
  app/core/        settings, database, encryption, passwords, rate limits
  app/models/      SQLAlchemy tables
  app/schemas/     Pydantic input and output
  app/ai/          the one way to call Claude, and local embeddings
  app/connectors/  one class per job platform, and the guarded HTTP client
  app/services/    business logic: auth, profile, resume/, discovery/, matching/, tailoring/, visa/, email/, storage, account
  app/api/         HTTP routes, kept thin
  alembic/         migrations
  tests/           run against real PostgreSQL and Redis
frontend/
  src/app/(auth)/  sign-up, login, verification, password reset
  src/app/(app)/   dashboard, jobs, visa, companies, profile, resumes, preferences, settings
  src/components/  shared editors; ui/ holds shadcn-style primitives on Radix
  src/lib/         API client; schema.ts is generated from docs/openapi.json
  e2e/             Playwright tests
planned: app/worker (Celery), app/agent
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

**The look of a resume is data too.** `services/resume/sections.py` finds the headings, also unusual ones
that look like the others, and stores the look with the content (`ResumeContent.style`). `render.py` lays out
every PDF and Word file from it, and steps down to 8 points to keep the number of pages.

**A new reading never overwrites the user.** `services/resume/compare.py` compares three things: the present
value, the new reading, and earlier readings of the user's files. A value that no reading contains was typed
in. It stays, and the user can choose otherwise. This serves both "Read again" and "Copy to profile".

**Nothing invented.** The resume is the source of truth. Claude returns schema-constrained output,
then `services/resume/grounding.py` checks each value against the text of the file. Names, employers,
titles, dates, skills and qualifications that do not occur in it are removed and listed as warnings.
Without a key, or if Claude is unavailable, the rule-based reader runs and the result says so.

**Untrusted text.** Resume text is passed to Claude as data, in a request without tools. Combined with
the grounding check, instructions hidden in a file cannot add content or trigger actions. Job postings
get the same treatment, and submission approval will be enforced in the backend, not by
a prompt.

**Isolation.** Every query is filtered by the owner. A record that belongs to someone else returns
404. `tests/test_isolation.py` covers each resume route with a second user, and checks that every
route outside sign-up and login refuses anonymous requests.

**Jobs are shared, following is personal.** A posting is stored once per job board. What a user types
about a company stays in their own `user_companies` row and never changes what others see. A user can
open only jobs of companies they follow; anything else is 404.

**A company is connected only when it is certain.** An address on a known platform, or a careers page
that links to one, is proof. From a name alone, likely boards are tried, and one is connected
automatically only if the platform itself states the same company name. Otherwise the user chooses.

**Closing jobs is careful.** A failed check changes nothing. An empty answer closes jobs only when it
repeats. Each board has a lock and a minimum interval, so many followers cause one request.

**Unknown stays unknown.** Country, level, salary and requirements are stored only when the posting
states them, and a preference never hides a job for something it does not state.

**The score is computed, not asked for.** `matching/score.py` rates six criteria from 0 to 100 and takes
the weighted average of those that are known. With less than 45% of the weight known there is no score.
Claude can read requirements, but never sets a score or decides eligibility.

**Eligibility is separate from the score.** A posting that refuses sponsorship, or asks for a citizenship
the user does not have, is "not eligible" however high it scores, and the recommendation says so.

**Sponsorship is judged per job and country, from quotes.** "Confirmed" needs a statement in the posting
itself. A register entry makes it "likely" at most, because a registered employer does not sponsor every
job. Statements in the posting outrank the register. Every piece of evidence keeps its quote, source
address, date and confidence.

**Little is sent to Claude.** For a review, it gets experience, education, skills and projects, without
name, contact details, nationality or visa situation. Quotes from the profile that do not occur in it are
dropped. Embeddings are computed on the server; the model file is checked against a fixed SHA-256.

**A tailored resume is a resume of its own.** `resumes.is_tailored` and `job_id` mark it. The original is
never changed, and `shortlisted_jobs.resume_version_id` points at one unchangeable version, set only by the
user's approval. The approval names the revision that was on the screen, so a proposal that changed in the
meantime is refused. Editing the resume later does not change what is approved.

**Suggested texts are checked by code.** `tailoring/checks.py` refuses a rewrite with a number, skill, name or
word that its original does not have, apart from listed synonyms and words without content, and one that drops a
modest word such as "helped". Order is decided by rules and only rearranges. The user's own wording is
allowed, with a note of what is new.

**Outbound requests.** Careers pages can be any address, so the client allows only https on public
hosts, connects to the address it checked, checks every redirect again, honours robots.txt, and limits
size and time. Behind an outbound proxy, the proxy resolves names and has to block internal ones.
Descriptions become plain text before storage, and the frontend never renders HTML from a job page.

**Websites without an interface are read like a visitor would** (`connectors/sites.py`, `postings.py`).
Links that share one address pattern and an identifier are postings. More come from following pages and
the site map. A posting is read from its schema.org data if there is any, else from the main text of the
page or from data embedded in it. Only pages that show nothing this way are opened in a browser
(`app/browser/`). The browser reaches the internet only through a small proxy that refuses private
addresses. robots.txt is respected, a site that answers with a refusal is not tried in another way, and
the browser does not pretend to be a person's.

**A board may be read in part** (`Board.partial`). A job missing from a partial reading stays open until a
direct look shows that it is gone. Known postings (`Board.unchanged`) are not downloaded again.

**To add a platform,** write a class with the members of `Connector` in `app/connectors/base.py` and
list it in `app/connectors/__init__.py`.

**The database decides what is due, not the queue.** Beat only sends a "tick" every minute. A tick claims due
schedules and emails with row locks (`services/automation/schedules.py`, `services/email/queue.py`), so
several workers, restarts and lost messages neither lose work nor do it twice. A schedule missed several
times runs once. Times are kept as local clock times and computed with the time zone of the user, so they stay
the same when the clocks change.

**Each email is sent once.** `email_delivery_logs` has a unique key per user and occasion. The row is claimed
before sending, passes its key on to the provider where that is supported, and is tried again after 1, 5, 30
and 120 minutes. Settings are checked again right before sending. A bounce or complaint, reported by the
signed Resend webhook, pauses the emails to that address.

**Without the queue** the API does the work itself, so uploads and searches by hand still work. The Automation
page says when the worker is not running. Task arguments are ids, never personal data. Work that was
interrupted can be started again: a resume after 10 minutes, a company lookup after 15 and a search after 30.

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

Built in Phase 2:

| Table | Key columns and rules |
|---|---|
| `companies` | shared; created only after a job board was read |
| `company_sources` | unique (`ats`, `token`); last check, last error |
| `user_companies` | who follows what, with own name, category and so on; unique per user by company and by name |
| `jobs` | shared; unique (`source_id`, `external_id`); `closed_at`, `duplicate_of_id` |
| `job_events` | changed, closed and reopened, with old values |
| `discovery_runs` | one search of one user, with the result per company |

Built in Phase 3:

| Table | Key columns and rules |
|---|---|
| `job_analyses` | shared, one per job; requirements and pgvector embeddings; redone when the posting changes |
| `job_matches` | one per user and job; score, eligibility and sponsorship in plain columns for filtering, encrypted explanation and review |
| `visa_evidence` | belongs to a company, and optionally to one job, which keeps the two levels apart |
| `sponsor_registers`, `registered_sponsors` | the latest copy of each register, with publication date |

Built in Phase 4:

| Table | Key columns and rules |
|---|---|
| `shortlisted_jobs` | one per user and job; choice, status, encrypted suggestions, approved resume version |
| `resumes`, `resume_versions` | new columns `is_tailored`, `job_id` and `based_on_version_id` |

Built in Phase 5:

| Table | Key columns and rules |
|---|---|
| `schedules` | many per user; local times and weekdays, filters, `next_run_at` |
| `email_schedules`, `email_preferences` | one each per user; time of the summary, kinds of alerts, pause |
| `email_delivery_logs` | unique (`user_id`, `idempotency_key`); status, attempts, encrypted content |
| `notifications` | unique (`user_id`, `dedupe_key`), `read_at` |
| `users`, `job_matches`, `discovery_runs` | new columns `timezone`; `announced_at`; trigger, schedule and attempts |

Email templates are files in `app/services/email/templates`, with a version number in the log, not a table.

Primary keys are UUIDs. All other user-owned rows are deleted with the user by foreign keys.

**Planned**, one migration per phase:

| Phase | Tables | Main relationships |
|---|---|---|
| 6 | `applications`, `application_answers`, `approvals` | applications reference job, profile version and resume version; an approval stores a hash of exactly what was approved |
| 7 | `application_events` | append-only status history |

## API

Routes, all under `/api` (details in `docs/openapi.json`):

| Area | Routes |
|---|---|
| Auth | `POST /auth/register`, `/resend-verification`, `/verify-email`, `/login`, `/logout`, `/forgot-password`, `/reset-password`, `/change-password`; `GET /auth/me`, `/auth/sessions`; `DELETE /auth/sessions/{id}` |
| Profile | `GET` and `PATCH /profile`; `GET /profile/versions`, `/profile/versions/{n}`; `POST /profile/versions/{n}/restore` |
| Resumes | `GET` and `POST /resumes`; `GET`, `PATCH` and `DELETE /resumes/{id}`; `POST /resumes/{id}/file`; `POST /resumes/{id}/read-again`; `PUT /resumes/{id}/content`; `GET /resumes/{id}/versions/{n}`; `POST .../parse`; `GET .../profile-changes`; `POST .../apply-to-profile`; `GET .../download?format=original\|pdf\|docx` |
| Companies | `GET` and `POST /companies`; `PATCH` and `DELETE /companies/{id}`; `POST .../retry`, `.../choose` |
| Jobs | `GET /jobs`, `/jobs/{id}`, `/jobs/summary`, `/jobs/countries`; `POST /jobs/score`, `/jobs/{id}/review` |
| Job resumes | `GET /shortlist`; `PUT` and `DELETE /jobs/{id}/shortlist`; `GET`, `PUT` and `PATCH /jobs/{id}/resume`; `POST .../approve`, `.../approve-version`; `GET .../draft?format=pdf\|docx` |
| Visa | `GET /visa` |
| Discovery | `GET` and `POST /discovery-runs` |
| Automation | `GET /automation`; `PUT /automation/timezone`; `POST /automation/schedules`; `PUT` and `DELETE /automation/schedules/{id}` |
| Notifications | `GET /notifications`; `POST /notifications/read` |
| Emails | `GET /email`; `PUT /email/settings`; `POST /email/send-now`, `/email/confirm-address`, `/email/unsubscribe`, `/email/unsubscribe/one-click`, `/email/webhooks/resend` |
| Account | `GET /account/export`; `POST /account/delete` |

**Planned** areas: `/applications`, `/answers`, `/approvals`, `/analytics`.

## External services

| Service | Needed for | Credentials | Status |
|---|---|---|---|
| Claude API | Resumes, job requirements and reviews, and later writing | `ANTHROPIC_API_KEY` | Built, optional |
| SMTP | Email, also as a fallback | `SMTP_*` | Built |
| Resend | Email, delivery reports | `RESEND_API_KEY`, `RESEND_WEBHOOK_SECRET` | Built, not tried live |
| Amazon SES, SendGrid | Email | `SES_REGION` and `AWS_*`; `SENDGRID_API_KEY` | Built, not tried live |
| S3 or compatible | Files | `S3_*`, `AWS_*` | Built, optional |
| Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Oracle job boards | Discovery | None, public interfaces | Built |
| Company websites, iCIMS, Google Careers | Discovery | None, public pages | Built |
| Wikidata | A company's website from its name | None | Built |
| Embedding model | Semantic matching | None; all-MiniLM-L6-v2, downloaded once | Built |
| Government sponsor registers | Visa evidence | None; gov.uk and ind.nl | Built |
