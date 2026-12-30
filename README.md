# JobPilot AI

A multi-user assistant for job applications. The plan covers profile and resumes, job discovery,
matching, visa research, tailored resumes, applying, and tracking.

**Status: version 1.0, all 9 phases are built.** You can create an account, upload resumes, maintain a
versioned profile and job preferences, follow companies, and search their open jobs. Job boards on
Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Oracle and iCIMS, Google's job site and most other
company websites are read on your schedule, and when you ask for it. Sites that do not allow
automated reading are left alone, and the app says so. A daily
email sums up what is new, and strong matches can be sent at once. Each job gets a match score
with an explanation, a separate answer to whether you may apply, and evidence about visa sponsorship.
For each job there is your resume as it is or a version tailored to the job.

JobPilot also applies: press "Apply for me" on a job, or switch on automatic applying with a lowest score and a
daily limit. It fills in the company's form, checks every answer and sends it without asking for approval. It
stops and asks when an answer is missing or uncertain, or when the website wants to see a person, and it calls an
application sent only when the website confirms it. The Applications page follows every job from the
shortlist to the offer, with interviews, follow-ups, notes and reminders. See [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md) for what is done and what comes next, and
[ARCHITECTURE.md](ARCHITECTURE.md) for how it works.

## Run it with Docker

```sh
cp .env.example .env
# Set ENCRYPTION_KEYS in .env to the output of:
openssl rand -base64 32 | tr '+/' '-_'
docker compose up --build
```

Open http://localhost:3000. The confirmation email arrives in the local test inbox at
http://localhost:8025, not in a real one.

Automatic searches and emails need the `worker` and `beat` services, which start with the others. Nothing
happens while the computer sleeps or Docker is off. A search that was missed runs once after the start.

To get emails in a real inbox, set `EMAIL_PROVIDER` and its key in `.env`. With Resend, create a key, set
`EMAIL_PROVIDER=resend`, `RESEND_API_KEY` and an `EMAIL_FROM` address of a domain that you verified there.

Optional: set `ANTHROPIC_API_KEY` in `.env`. Claude then reads resumes, reads the requirements of your
best matching jobs, and on request reviews a job or words your resume for it. Without it, rules do the reading, which needs
more correction by hand, and scores work without the reviews, and tailoring only changes the order of skills, points and projects. Claude usage is billed to your key.

The first time jobs are scored, the server downloads a language model (about 80 MB, runs locally, free)
and the British and Dutch registers of visa sponsors. Without internet access to them, scoring still
works, with less information.

## Run it without Docker

You need Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22, PostgreSQL 16 with
[pgvector](https://github.com/pgvector/pgvector), and Redis. The migration runs `CREATE EXTENSION vector`,
which may need a database administrator.

```sh
# API, on port 8000
cd backend
cp ../.env.example .env    # set ENCRYPTION_KEYS, and EMAIL_PROVIDER=file to write emails to var/outbox
uv sync
uv run playwright install chromium    # for websites that show their jobs only in a browser
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --no-proxy-headers

# Automatic searches and emails, in another terminal
cd backend
uv run celery -A app.worker.main worker --beat --pool threads --concurrency 8

# Web app, on port 3000, in another terminal
cd frontend
npm ci
npm run dev
```

The default database is `jobpilot` on localhost, with user and password `jobpilot`. Change
`DATABASE_URL` to use another one.

## Tests

```sh
cd backend && uv run pytest && uv run ruff check .
cd frontend && npm run typecheck && npm run lint && npm run test:e2e
```

Backend tests create and drop the database `jobpilot_test`; browser tests use `jobpilot_e2e`. The
database user needs `CREATEDB`. Browser tests need Chromium (`npx playwright install chromium`). Backend
tests with a real browser run when `BROWSER_PATH` names a Chromium (and `BROWSER_SANDBOX=false` as root).
They fill in practice forms on this machine; the browser cannot reach any other address during tests.
Tests use a fictional resume and invented jobs, and never call the Claude API, a real job platform or a register.

## API

Interactive documentation is at http://localhost:8000/api/docs when the API runs without Docker. The
same schema is in [docs/openapi.json](docs/openapi.json). After changing a route or schema:

```sh
cd backend && uv run python -m scripts.export_openapi
cd ../frontend && npm run types:api
```

GitHub runs all of this for every change ([tests.yml](.github/workflows/tests.yml)), and also starts the production files.

## Settings and going online

[.env.example](.env.example) lists every setting. [DEPLOYMENT.md](DEPLOYMENT.md) explains how to run JobPilot on a
server with HTTPS, backups and updates, and [SECURITY.md](SECURITY.md) how data is protected. Keep a copy of
`ENCRYPTION_KEYS` in a safe place: stored profiles and files cannot be read without it.
