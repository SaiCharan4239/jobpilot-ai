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
- [x] PDF and Word downloads that follow the uploaded file: headings and their order, fonts, sizes, bold words, number of pages
- [x] Read a file again after the reader improved, and keep the edits made in the app
- [x] Copy reviewed resume content into the profile, change by change; what the user typed is marked and stays by default
- [x] Data export and account deletion
- [x] Encryption at rest, rate limits, audit log, user isolation tests

Known limitations:

- Reading with Claude is tested against a stand-in, not yet against the live API. It needs a key.
- Resend is untested against the live service. SMTP is tested with Mailpit, and S3 with moto.
- Scanned or image-only resumes are refused, with an explanation.
- The rule-based reader expects common English section headings. Other layouts need Claude or edits.
- Made documents have one column. Columns, tables, icons and photos of the uploaded file are not
  copied, on purpose, as many applicant tracking systems cannot read them.
- Values from before a user removed them by hand can come back when a file is read again. Removed
  skills and points stay removed.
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
  finds "Product Marketing Manager". Target cities and industries are not used yet.
- Requirements, years and education are read by rules, mostly for English postings, and can be missing.
- Greenhouse salaries and employment types are not in its job list, so they are not shown.
- SmartRecruiters needs one request per description. A run reads up to 200 new ones, and later runs the rest.
  A description that was read once is not read again when it changes.
- Location names are matched to countries by rules. Unclear ones stay "not clear" and are not filtered out.
- Company descriptions are not collected.

## Phase 3: AI intelligence (done)

- [x] Job requirements read by rules, and by Claude for the best matches when a key is set
- [x] Semantic comparison with a local embedding model and pgvector
- [x] Weighted match score with an explanation per criterion; weights can be changed in the preferences
- [x] Eligibility kept separate from suitability; a job that is not open to the user is never recommended
- [x] Sponsorship evidence with quote, source, date and confidence, for company and job separately
- [x] British and Dutch sponsor registers
- [x] Visa opportunities page, filters and sorting by match, eligibility and sponsorship
- [x] New scores after a search, a profile or preference change, and a resume copied to the profile
- [x] Review of one job by Claude, on request

Checked on 2026-12-28 through the whole app with a fictional person and 1,034 real jobs of four companies.

Known limitations:

- Reading and reviewing jobs with Claude is tested against a stand-in, not yet against the live API.
- Sponsorship statements are found by rules for English postings. Other languages show as "not stated".
- Only the United Kingdom and the Netherlands have a register here. For other countries, only the posting counts.
- Registers list legal names. The match is by name, so it is evidence and not proof, and a trading name can be missed.
- Skills are recognised from a list, mostly technical and business terms. Others are missed without Claude.
- Scoring runs inside the API process until Phase 5. An interrupted one can be started again on the Jobs page.

## Phase 4: Resume optimization (done)

- [x] Shortlist, with an open task on the dashboard until a resume is settled
- [x] Per-job choice: tailor, use the existing resume, or see the suggestions first
- [x] Comparison with the job: keywords, skills only in the profile, missing skills, measurable results, format checks
- [x] New order of skills, points and projects by rules; new summary and points by Claude when a key is set
- [x] Check of every written text against the resume; accept, reject or rewrite each suggestion
- [x] Approval of exactly what was shown, stored as a resume version of its own, with PDF and Word
- [x] Later edits are used for the job only after a new approval; history of versions and the jobs they belong to

Known limitations:

- Writing with Claude is tested against a stand-in, not yet against the live API. The check of its texts is
  strict, so useful suggestions may be left out too.
- The check compares words. A summary could still combine true words from different jobs in a misleading way,
  so the user sees every text next to the original before approving.
- The strict word lists are English. For resumes in other languages, most new wordings are left out.
- Format checks look at the content that was read, not at the layout of the uploaded file.
- Project descriptions are reordered but not reworded.

## Phase 5: Scheduling and email (next)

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
