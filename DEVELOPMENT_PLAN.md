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

## Phase 2: Job discovery (done, with the platforms below)

- [x] Companies: add, remove, import a list or CSV, own category, industry and country, include in searches or not
- [x] Find the job board from a careers page, a website or a company name; the user confirms when it is not certain
- [x] Connector interface, with Greenhouse, Lever (also EU), Ashby and SmartRecruiters
- [x] Job extraction, normalization, duplicate detection, closing and reopening, change history
- [x] Search run on request, job list with filters, comparison with job preferences, job details
- [x] Any careers page (added 2026-12-30): connectors for Workday, Oracle Recruiting, iCIMS and Google, and a
      general reader for company websites (links, following pages, site maps, schema.org data, and a real
      browser for pages made by scripts). SAP SuccessFactors sites go through the general reader.

Checked against real boards on 2026-12-28: Ashby, Greenhouse and Lever (through the whole app), and
SmartRecruiters (connector only). Lever EU was only checked for an unknown board.

Known limitations:

- Jobs come only from followed companies.
- "Fits my preferences" compares stated facts and the words of the job title. "Product Manager" also
  finds "Product Marketing Manager". Target cities and industries are not used yet.
- Requirements, years and education are read by rules, mostly for English postings, and can be missing.
- Greenhouse salaries and employment types are not in its job list, so they are not shown.
- Any careers page was checked live on 2026-12-30 with Bolt, Google, NVIDIA (Workday), JPMorgan Chase (Oracle)
  and SAP. iCIMS could not be reached from the build environment and is tested with invented pages only.
- A website without a public interface gives what its pages show. Salary, contract type and date are
  often missing, and a redesign can stop the reading until the reader is adapted.
- A run reads up to 150 new postings of such a site, first those that fit its followers' roles and
  countries. Later runs read the rest.
- Google asks not to have its result pages paged through, so each role and country gives its newest 20 jobs.
- Workday lists its newest 2,000 jobs. Older ones are found by searching for the followers' roles.
- LinkedIn, Indeed and other portals are not read. Their terms do not allow it.
- Company websites are looked up by name in Wikidata, so small companies often need an address.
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
- An interrupted scoring can be started again on the Jobs page.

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

## Phase 5: Scheduling and email (done)

- [x] Celery and Beat; resume reading, lookups, scoring and searches run in the worker
- [x] Schedules per user, in their time zone: daily, twice a day, weekly or custom; add, change, pause, delete
- [x] Daily summary at 9:00 local time by default, also on days without new jobs; a summary on request
- [x] Immediate alerts, preferences, unsubscribing without login and with one click from the mail program
- [x] Delivery log, retries, idempotency, bounces and complaints; Resend, SES, SendGrid, SMTP and a fallback
- [x] Notifications in the app; clean-up of expired sessions, tokens and old logs

Known limitations:

- Resend, SES and SendGrid are tested against stand-ins, not the live services.
- Bounces and complaints are recorded for Resend only. For SES and SendGrid, see their own dashboards.
- Email templates are files in the code, not editable in the app.
- Nothing runs while the computer or Docker is off. Missed searches run once afterwards.
- The time zone is taken from the browser at the first visit and can be changed on the Automation page.

## Phase 6: Application automation (done)

Changed on 2026-12-30 by the owner's decision: applications are checked and sent by the agent, **without a human
approval step**, also for the resume. This replaces the approval rule of the original specification. The other rules
stay: no invented facts, ask when an answer is missing or uncertain, stop at CAPTCHA and login codes, and call an
application sent only when the website confirms it.

- [x] Answer bank, with answers per country where that matters; suggestions for questions that are often asked
- [x] Form reading and filling with Playwright: several pages, custom lists, questions that appear because of an answer
- [x] Answers from profile, preferences and bank; written answers by Claude, checked by rules and by a second reading
- [x] Checks before sending: job open, right page, not applied before, right person's resume, every answer certain,
      page shows exactly what was entered; stored with the application
- [x] Button pressed at most once; confirmation text, reference number and pictures are kept
- [x] CAPTCHA or login code: the user is told at once and uses the open page inside the app; the agent then goes on
- [x] Automatic applying: off by default, lowest score, limit per day and per company, all set by the user
- [x] Visas: the user chooses whether jobs are taken only with confirmed sponsorship, also with likely sponsorship, or
      whatever they say (the owner's decision of 2026-12-30). Forms are answered truthfully in every case
- [x] Each job says whether automatic applying takes it, with every reason why not
- [x] What needs a person is set aside: it does not use up the daily limit and does not hold up other applications
- [x] "Common answers": one page for what most forms ask, stored in the profile, the preferences and the answer bank
- [x] A box for a code that a company sends by email. JobPilot does not read the user's mailbox
- [x] Status per application, emails and notifications, applying by hand with the details to copy, export and deletion

Known limitations:

- Tested with practice forms on the same machine. No application was sent to a real employer while building it.
  Forms on Greenhouse, Lever and Ashby were opened and read only.
- These platforms run a bot check when a form is sent. JobPilot does not hide that it is automated, so some
  applications will be refused as spam or wait for the user. SmartRecruiters does not let automated browsers in at all.
- Sites that need an account, such as Workday, many Oracle sites and Google, have to be finished by hand.
- Files other than the resume, such as certificates or a cover letter file, are not supported.
- Personal questions are answered only with "prefer not to say", if the form offers that.
- Written answers need a Claude API key. Without one, the user is asked.
- The page for a check stays open for up to 30 minutes, four at a time. After that the application ends as
  not sent, or as unclear.
- Two applications run at the same time.

## Phase 7: Application tracking (done)

- [x] One list from the shortlist to the offer, with counts per status, search, country filter, sorting and pages
- [x] Statuses after sending (applied, assessment, interview, offer, rejected, withdrawn), changed by the user
- [x] Append-only history of what the agent and the user did
- [x] Applications entered by hand, and "I already applied" on a job; the agent does not apply for these again
- [x] Interviews and assessments with reminders a day and an hour before; follow-ups with a reminder on their day
- [x] Notes and reference number; coming appointments on the dashboard
- [x] Emails: application sent, reminders, and changes and appointments in the summary; each can be switched off
- [x] Export, deletion and isolation tests for the new data

Known limitations:

- JobPilot does not read the user's mailbox, so the user enters answers of companies.
- Reminders need the background service. If the computer was off, a reminder comes when it is on again, unless the
  interview has begun by then.
- "Awaiting submission approval" from the specification does not exist, because there is no approval step.
- "Discovered" jobs are on the Jobs page, not in this list.

## Phase 8: Analytics (done)

- [x] Response rate, interview rate, offers, rejections and time to an answer, for 3 months, 12 months or all time
- [x] Charts (Recharts): applications by month, company, country, role and status; open jobs by match score and sponsorship
- [x] Company and sponsorship tables; the numbers of every chart are also in a table
- [x] Dashboard: interviews, offers, rejections, jobs found so far and new today
- [x] Jobs list: application status on each job, and a filter for it

Known limitations:

- The results are as good as the stages that the user enters, because JobPilot does not read their mailbox.
- A job belongs to a role only if its title has all words of a target role; the rest is "Other roles".
- Dates are those of the time zone in the automation settings.
- Everything is calculated when the page opens. 2,000 applications take well under a second.

## Phase 9: Testing and deployment (done, not online)

- [x] Security review with tests, and the fixes it asked for; see [SECURITY.md](SECURITY.md)
- [x] All acceptance scenarios covered by tests (below)
- [x] Production setup for one server: HTTPS, separate networks, limits, health checks, backup and restore
- [x] The production setup is started and used by a script, `deploy/try.py`
- [x] Tests on GitHub for every change; deployment guide

Known limitations:

- Nothing is online yet. `deploy/to-server.sh` sets up a server and moves the data. It was tried on a machine of GitHub
  (ARM), not at Oracle, with a real domain or with a real Gmail account.
- Never tried live, for lack of accounts: the Claude API, Resend, SES, SendGrid, and sending to a real employer.
- The security review was not done by an independent person.
- One server. Load tests with many users were not done.

## Acceptance scenarios

"Browser" tests are in `frontend/e2e`, "server" tests in `backend/tests`. All use invented people, jobs and forms.

| # | Scenario | State | Tests |
|---|---|---|---|
| 1 | New user: sign up, resume, profile | Done | Browser: `foundation` |
| 2 | Five companies, three roles | Done | Browser: `discovery` |
| 3 | Automatic search | Done, with a real scheduled run | Browser: `automation`; server: `test_automation` |
| 4 | Matching is explained | Done | Browser: `discovery`; server: `test_matching` |
| 5 | Visa evidence | Done | Browser: `discovery`; server: `test_matching` |
| 6 | Tailored resume | Done; wording by Claude only against a stand-in | Browser: `tailoring`; server: `test_tailoring` |
| 7 | Filling an application, asking for what is missing | Done, with practice forms only | Browser: `applying`; server: `test_applying` |
| 8 | Sending | Changed by the owner: sent **without approval** after the checks; practice forms only | Browser: `applying`; server: `test_applying` |
| 9 | Daily email with and without new jobs | Done; email providers not tried live | Browser: `automation`; server: `test_automation` |
| 10 | Several users, separate data | Done, for every route | Browser: `foundation`; server: `test_security`, `test_isolation` |
| 11 | Profile change: new scores, sent applications stay as they were | Done | Browser: `foundation`; server: `test_matching`, `test_applying` |
