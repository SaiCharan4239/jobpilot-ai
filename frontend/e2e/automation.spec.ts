import { expect, test, type Page } from "@playwright/test";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { signUp, uniqueEmail } from "./helpers";

const job = (id: string, title: string) => ({
  id,
  title,
  location: "Berlin",
  address: { postalAddress: { addressCountry: "Germany" } },
  employmentType: "FullTime",
  workplaceType: "Hybrid",
  publishedAt: "2026-12-01T09:00:00.000+00:00",
  jobUrl: `https://jobs.ashbyhq.com/example/${id}`,
  descriptionHtml: `<p>About ${title}</p><h2>Requirements</h2><ul><li>Python</li></ul>`,
});

async function setBoard(page: Page, token: string, jobs: object[]) {
  expect((await page.request.put(`http://localhost:8200/boards/${token}`, { data: jobs })).ok()).toBeTruthy();
}

/** Text of all emails to this address with this subject. */
function mails(to: string, subject: RegExp) {
  const folder = join(process.env.E2E_DIR!, "outbox");
  return readdirSync(folder)
    .map((f) => readFileSync(join(folder, f), "utf8").replace(/=\r?\n/g, "").replace(/=3D/g, "="))
    .filter((m) => m.includes(`To: ${to}`) && subject.test(m.match(/^Subject: .*(\r?\n .*)*/m)?.[0] ?? ""));
}

test.use({ timezoneId: "Asia/Calcutta" });
test.beforeEach(({ page }) => {
  page.on("pageerror", (error) => {
    throw error;
  });
});

test("a search and a summary happen by themselves at the chosen time", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Waits for real time to pass, so once is enough");
  test.setTimeout(300_000);
  const board = `auto-${Date.now()}`;
  const email = uniqueEmail("ravi");
  await setBoard(page, board, [job(`${board}-1`, "Office Manager")]);
  await signUp(page, email);
  await page.goto("/companies");
  await page.getByRole("button", { name: "Add companies" }).click();
  await page.getByLabel("One company per line").fill(`Harbor Tech, https://jobs.ashbyhq.com/${board}`);
  await page.getByRole("button", { name: "Add company" }).click();
  await expect(page.getByRole("link", { name: "1 open job" })).toBeVisible();
  await setBoard(page, board, [job(`${board}-1`, "Office Manager"), job(`${board}-2`, "Night Baker")]);

  // The next full minute that is far enough away to finish both forms, in the user's own time.
  const at = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" }).format(
    new Date(Date.now() + 90_000),
  );
  await page.goto("/automation");
  await expect(page.getByLabel("Time zone")).toHaveValue("Asia/Kolkata");
  await page.getByRole("button", { name: "Edit: Every day at 07:00" }).click();
  await page.getByLabel("Time", { exact: true }).fill(at);
  await page.getByLabel("Tell me about matches from").fill("0");
  await page.getByRole("button", { name: "Save schedule" }).click();
  await expect(page.getByRole("heading", { name: `Every day at ${at}` })).toBeVisible();

  await page.goto("/emails");
  await page.getByLabel("Time", { exact: true }).fill(at);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Changes saved")).toBeVisible();

  // Nobody touches the app from here on.
  await expect.poll(() => mails(email, /new matching job/).length, { timeout: 200_000, intervals: [2000] }).toBe(1);
  const [summary] = mails(email, /new matching job/);
  expect(summary).toContain("Night Baker, Harbor Tech");
  expect(summary).toContain("Your JobPilot search is running successfully.");

  await page.goto("/notifications");
  // The older job was not announced before either.
  await expect(page.getByRole("link", { name: /2 new matching jobs/ })).toBeVisible();
  await expect(page.getByText(/Night Baker at Harbor Tech/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Notifications, 1 unread" })).toBeVisible();
  await page.getByRole("button", { name: "Mark all as read" }).click();
  await expect(page.getByText("You have read everything.")).toBeVisible();
  await page.goto("/automation");
  await expect(page.getByText("1 company, 1 new and 0 closed jobs")).toBeVisible();
  await expect(page.getByText("Automatic", { exact: true })).toBeVisible();
  await page.goto("/emails");
  await expect(page.getByText("Sent", { exact: true }).first()).toBeVisible();
});

test("schedules can be added, paused and deleted", async ({ page }) => {
  await signUp(page, uniqueEmail("mara"));
  await page.goto("/automation");
  await page.getByRole("button", { name: "Add a schedule" }).click();
  await page.getByLabel("How often").selectOption("custom");
  await page.getByRole("button", { name: "Add a time" }).click();
  await page.getByLabel("Time 1", { exact: true }).fill("18:30");
  await page.getByRole("button", { name: "Add schedule" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Leave at least an hour" })).toBeVisible();
  await page.getByLabel("Time 1", { exact: true }).fill("06:30");
  await page.getByLabel("Friday").uncheck();
  await page.getByRole("button", { name: "Add schedule" }).click();
  const name = "Monday, Tuesday, Wednesday and Thursday at 06:30 and 18:00";
  await expect(page.getByRole("heading", { name })).toBeVisible();
  await page.getByRole("button", { name: `Pause: ${name}` }).click();
  await expect(page.getByRole("heading", { name: `${name} Paused` })).toBeVisible();
  await page.getByRole("button", { name: `Delete: ${name}` }).click();
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.getByRole("heading", { name })).toBeHidden();
  await expect(page.getByRole("heading", { name: "Every day at 07:00" })).toBeVisible();
});

test("a summary on request, and unsubscribing from the email", async ({ page, browser }) => {
  const email = uniqueEmail("ines");
  await signUp(page, email);
  await page.goto("/emails");
  await page.getByRole("button", { name: "Send me a summary now" }).click();
  await expect(page.getByText("Summary on request")).toBeVisible();
  await expect(page.getByText("Sent", { exact: true })).toBeVisible({ timeout: 20_000 });
  const [mail] = mails(email, /No new matching jobs/);
  const link = mail.match(/http:\/\/localhost:3100(\/unsubscribe\?token=[\w=-]+)/)![1];

  // From another device, without logging in.
  const other = await (await browser.newContext()).newPage();
  await other.goto(link);
  await other.getByRole("button", { name: "Stop both" }).click();
  await expect(other.getByRole("heading", { name: "Done" })).toBeVisible();
  await other.goto("/emails");
  await expect(other).toHaveURL(/login/);
  await page.reload();
  await expect(page.getByLabel("Pause all summaries and alerts")).toBeChecked();
  await expect(page.getByText("Switched off")).toBeVisible();
});
