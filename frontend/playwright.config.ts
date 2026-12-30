import { defineConfig, devices } from "@playwright/test";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// Shared with the test workers through the environment.
process.env.E2E_DIR ??= mkdtempSync(join(tmpdir(), "jobpilot-e2e-"));
const dir = process.env.E2E_DIR;
const origin = "http://localhost:3100";

export default defineConfig({
  testDir: "./e2e",
  outputDir: "test-results",
  timeout: 60_000,
  forbidOnly: !!process.env.CI,
  use: {
    baseURL: origin,
    trace: "retain-on-failure",
    // Set this to use a Chromium that is already installed.
    launchOptions: { executablePath: process.env.CHROMIUM_PATH },
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  webServer: [
    { command: "node e2e/fake-ats.mjs", url: "http://localhost:8200/health" },
    {
      // A database of its own, recreated on every run.
      // With the real background service: a worker, and the scheduler that wakes it every minute.
      command: [
        "uv run python -m scripts.reset_e2e_db",
        `(uv run celery -A app.worker.main worker --beat --pool threads --concurrency 8 -s ${join(dir, "beat")} & ` +
          "uv run uvicorn app.main:app --port 8100 --no-proxy-headers)",
      ].join(" && "),
      cwd: "../backend",
      url: "http://localhost:8100/api/health",
      env: {
        ENVIRONMENT: "test",
        FRONTEND_URL: origin,
        DATABASE_URL:
          process.env.E2E_DATABASE_URL ??
          "postgresql+psycopg://jobpilot:jobpilot@localhost:5432/jobpilot_e2e",
        REDIS_URL: process.env.E2E_REDIS_URL ?? "redis://localhost:6379/14",
        STORAGE_BACKEND: "local",
        STORAGE_LOCAL_PATH: join(dir, "storage"),
        EMAIL_PROVIDER: "file",
        EMAIL_OUTBOX_PATH: join(dir, "outbox"),
        ANTHROPIC_API_KEY: "",
        EMBEDDINGS_ENABLED: "false",
        SPONSOR_REGISTERS_ENABLED: "false",
        ATS_API_OVERRIDES: JSON.stringify(
          Object.fromEntries(
            ["ashby", "greenhouse", "lever", "lever_eu", "smartrecruiters", "workday", "oracle", "wikidata"].map((id) => [id, "http://localhost:8200"]),
          ),
        ),
        BROWSER_PATH: process.env.CHROMIUM_PATH ?? "",
        BROWSER_SANDBOX: process.env.CHROMIUM_PATH ? "false" : "true",
        DISCOVERY_MIN_INTERVAL_MINUTES: "0",
      },
    },
    {
      command:
        "npm run build && cp -r .next/static .next/standalone/.next/ && node .next/standalone/server.js",
      url: `${origin}/login`,
      timeout: 180_000,
      env: { BACKEND_URL: "http://localhost:8100", PORT: "3100", HOSTNAME: "localhost" },
    },
  ],
});
