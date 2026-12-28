# Phase 6: unfinished work

Paused on 2026-12-29 (IST). `main` is the working Phase 5 version. Nothing here has been run or tested.

## Written so far
- `backend/app/models/applying.py`: `application_answers` (answer bank), `applications`, `approvals`
- `backend/app/schemas/applying.py`; new email settings `include_applications`, `alert_applications`
- `playwright` added to the backend dependencies

## Still to do
Migration 0006, form reader, answer finding, submission, live view, API, pages, emails, practice forms, tests,
Docker image with Chromium, docs. The new email settings break the email page until the migration exists.

## Design
- **Prepare**: a browser reads the form (all frames, open shadow roots). Labels are untrusted data. Known answers come
  from profile, preferences and answer bank (exact question or topic, per country). Similar questions and drafts need a
  check by the user. Consent and questions on origin, health and so on are never filled in. Unknown: ask.
- **Next pages** are read only when the user asks, with every POST and navigation blocked, so nothing leaves before approval.
- **Approve**: names a hash of form, answers, job and resume version. The resume file is stored as approved.
- **Send**: read the form again, stop if it changed, fill, read back and compare. Commit `approvals.sent_at` before the
  button is pressed. Never press twice; an unclear result becomes `unclear` and the user says what happened.
- **CAPTCHA, code or any bot check**: fill, then pause as `needs_you`. The user sees the page live in JobPilot (encrypted
  frames and input events through Redis) and presses the site's button. No disguising of the browser.
- **Submitted** only after a confirmation on the site, or marked separately as "you told us".
- **By hand**: if the form cannot be read, show the official link, details to copy and the resume.
- **Network**: the browser goes through a small proxy that allows public addresses only; in tests, this computer only,
  so a test can never reach an employer.
- A separate `browser` service in Docker Compose with its own queue, non-root and with the Chromium sandbox.

## Found out
- Greenhouse, Lever and Ashby run a bot check when an application is sent, according to public notes by others, so the
  user will usually press the last button there. Ashby is reported to refuse automated browsers as spam even then.
- From this workspace, application pages could not be rendered: their sites are blocked. Greenhouse's public API gives
  the questions with `?questions=true`.
