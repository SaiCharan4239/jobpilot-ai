# Security

What protects people's data, what the review for version 1.0 (30 December 2026) changed, and what stays open.
The review was done by the author of the code, with `backend/tests/test_security.py` as its result. It does not
replace a test by an independent person before many people use the app.

## What is protected, and how

| Risk | Protection |
|---|---|
| One user sees another's data | Every query is limited to the logged-in user. A test calls every route that has an id with the ids of another user and compares the whole database before and after. |
| Stolen database or files | Profiles, resumes, answers, notes, form contents and files are encrypted (Fernet). Passwords are Argon2id hashes, and login and email tokens are stored as hashes only. Email addresses, job titles, companies, statuses and job preferences are not encrypted. |
| Stolen login | HttpOnly, SameSite, Secure cookie; devices can be logged out; a new password ends all other sessions; limits per address and per account. |
| Writes from other websites | Every write needs the app's own `Origin`. |
| Scripts in job postings or emails | Postings are shown as text. The content security policy allows nothing from other sites. |
| A posting or form that gives orders to the AI | Its text is marked as data, Claude has no tools, and code checks each answer against the profile and resume. |
| A web address that leads into the server's network | Only https and public addresses. The address that was checked is the one that is used, also after redirects. The worker's browser gets out only through a proxy with the same rule. |
| Harmful resume files | Type checked by content; limits for size, unpacked size and pages. Read in a separate process with limits for time and memory. |
| Wrong or double applications | Checks before sending, the button is pressed at most once (once more only after the user entered a code that the website asked for), and an unclear result is never sent again. CAPTCHA and login codes are left to the user. |
| Unsafe settings | In production, the app does not start with http, test settings, the example database password, or without a real email provider. |

## Changed by the review

- Resumes are read in a process of their own, so a file that hangs or fills the memory does not stop the app.
- Requests that are too large are refused before they are read, and every account has a limit of requests per minute.
- The content security policy covers scripts, styles, pictures and connections. Camera, microphone and location are off.
- Production refuses more unsafe settings and does not publish the API documentation.
- Accounts whose email was never confirmed are deleted after 30 days, and audit entries after 365 days.
- Dependencies are checked for known problems on GitHub with every change.

## Known and accepted

- **There is no approval before sending.** That was the owner's decision. Automatic applying is off until a user
  switches it on, and has a limit per day.
- The policy allows inline scripts, because Next.js uses them in its pages.
- There is no second factor at login.
- Whoever holds `ENCRYPTION_KEYS` and the database can read everything. The keys are on the server that runs the app.
- Resume texts and job texts are sent to Anthropic when an API key is set, and email contents to the email provider.
- Pillow 13.0.0 has a published problem without a fix, CVE-2026-137940, in `ImageMath`. JobPilot does not use that part.

## Duties of whoever runs it for others

This is not legal advice. Offering the app to other people makes you responsible for their personal data, in the EU
under the GDPR: a privacy notice, a contract with the hosting, email and AI providers, and a reply to requests. The
app has data export and account deletion for the last one. Backups keep deleted accounts for up to 14 days.

## Reporting a problem

Open a private security advisory on GitHub (Security > Advisories), not a public issue.
