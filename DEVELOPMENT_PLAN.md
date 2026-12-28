# Development plan

The working checklist. Update it in the same commit as the work. An item is ticked only when it has
backend logic, database storage, a usable screen and tests.

## Phase 1: Foundation (done)

- [x] Project setup, Docker, migrations
- [x] Registration, email confirmation, login, logout, password reset and change, device list
- [x] Profile: personal details, experience, education, skills, projects, certifications, work authorization
- [x] Job preferences
- [x] Profile versions, with history and restore
- [x] Resume upload (PDF, DOCX), reading, review, versions, main resume, replacement, deletion
- [x] Text-only PDF and Word downloads
- [x] Copy reviewed resume sections into the profile
- [x] Data export and account deletion
- [x] Encryption at rest, rate limits, audit log, user isolation tests

Known limitations:

- Reading with Claude is tested against a stand-in, not yet against the live API. It needs a key.
- Resend is untested against the live service. SMTP is tested with Mailpit, and S3 with moto.
- Scanned or image-only resumes are refused, with an explanation.
- The rule-based reader expects common English section headings. Other layouts need Claude or edits.
- Generated PDFs cover Latin, Greek and Cyrillic, but not Chinese, Japanese, Korean or Indic scripts.
- "Pause my job search" is stored, but there is no search to pause until Phase 5.
- Expired sessions and email tokens are refused, but are only cleaned up when the user logs in or asks
  for a new one. A cleanup job comes with Phase 5.

## Phase 2: Job discovery (done, with the platforms below)

- [x] Companies: add, remove, import a list or CSV, own category, industry and country, include in searches or not
- [x] Find the job board from a careers page, a website or a company name; the user confirms when it is not certain
- [x] Connector interface, with Greenhouse, Lever (also EU), Ashby and SmartRecruiters
- [x] Job extraction, normalization, duplicate detection, closing and reopening, change history
- [x] Search run on request, job list with filters, comparison with job preferences, job details
- [ ] Workday, iCIMS, Oracle Recruiting, SAP SuccessFactors, where public access is permitted.
      They are recognised, and the user is told that they are not supported yet.

Checked against real boards on 2026-12-28: Ashby, Greenhouse and Lever (through the whole app), and
SmartRecruiters (connector only). Lever EU was only checked for an unknown board.

Known limitations:

- Jobs come only from followed companies. Companies with their own job site are not covered.
- Searches start when the user asks. Automatic ones come with Phase 5. Searches and lookups run inside
  the API process, so a restart interrupts them; they can be started again after 15 to 30 minutes.
- "Fits my preferences" compares stated facts and the words of the job title. "Product Manager" also
  finds "Product Marketing Manager". Scoring comes in Phase 3. Target cities and industries are not used yet.
- Requirements, years and education are read by rules, mostly for English postings, and can be missing.
- Greenhouse salaries and employment types are not in its job list, so they are not shown.
- SmartRecruiters needs one request per description. A run reads up to 200 new ones, and later runs the rest.
  A description that was read once is not read again when it changes.
- Location names are matched to countries by rules. Unclear ones stay "not clear" and are not filtered out.
- Company descriptions and sponsorship evidence are not collected yet (Phase 3).
- Reading careers pages is tested with stand-ins, not yet with real sites.

## Phase 3: AI intelligence (next)

- [ ] Job description analysis, embeddings with pgvector
- [ ] Weighted match score with configurable weights, eligibility kept separate from suitability
- [ ] Sponsorship evidence with source, date and confidence, for company and job separately

## Phase 4: Resume optimization

- [ ] Per-job choice: tailor, use existing, or preview changes
- [ ] Tailoring with the grounding check, approve, reject or edit each change

## Phase 5: Scheduling and email

- [ ] Celery and Beat, per-user schedules in the user's time zone; move resume reading there
- [ ] Daily digest, including days without new jobs; immediate alerts; preferences; unsubscribe
- [ ] Delivery log, retries, bounces, idempotency; in-app notifications

## Phase 6: Application automation

- [ ] Answer bank
- [ ] Form detection and filling with Playwright; pause for CAPTCHA and MFA
- [ ] Submission only with a stored approval that matches the exact content; confirmation capture

## Phase 7: Application tracking

- [ ] Statuses with history, manual entries, notes, interviews, follow-ups

## Phase 8: Analytics

- [ ] Metrics and charts

## Phase 9: Testing and deployment

- [ ] All 11 acceptance scenarios end to end; security review; production deployment

## Acceptance scenarios

| # | Scenario | State |
|---|---|---|
| 1 | New user | Everything except configuring an automatic search (Phase 5) |
| 10 | Multi-user isolation | Profiles, preferences, resumes, sessions, followed companies and jobs; extended in each phase |
| 11 | Profile modification | Versioning works; its effect on searches and applications comes in Phases 3 and 6 |
| 2 | Five companies, three roles | Done, in backend and browser tests |
| 3 to 9 | Matching to daily email | Not started |
