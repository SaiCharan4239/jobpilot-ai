import { expect, type Page } from "@playwright/test";
import { signUp, uniqueEmail, test } from "./helpers";

const ATS = "http://127.0.0.1:8200";
const run = Math.random().toString(36).slice(2, 8);

/** A user with a profile, a resume, and one job whose form is a practice form on this machine. */
async function setUp(page: Page, name: string, form: string, fullName = "Lena Hartwig") {
  const board = `${form}-${test.info().project.name}-${run}`;
  await page.request.put(`${ATS}/boards/${board}`, {
    data: [
      {
        id: board,
        title: "Glass Engineer",
        location: "Berlin",
        address: { postalAddress: { addressCountry: "Germany" } },
        publishedAt: "2026-12-01T09:00:00.000+00:00",
        jobUrl: `https://jobs.ashbyhq.com/example/${board}`,
        applyUrl: `${ATS}/form/${form}/${board}`,
        descriptionHtml: "<p>Work with glass.</p>",
      },
    ],
  });
  await signUp(page, uniqueEmail(name));
  const headers = { origin: "http://localhost:3100" };
  const patched = await page.request.patch("/api/profile", {
    headers,
    data: { base_version: 1, personal: { full_name: fullName } },
  });
  expect(patched.ok()).toBeTruthy();
  await page.goto("/resumes");
  await page.locator("input[type=file]").first().setInputFiles("e2e/one-page-resume.pdf");
  await expect(page.getByRole("link", { name: /one-page-resume/ }).or(page.getByRole("heading", { name: /one-page-resume/ })).first()).toBeVisible();
  await page.goto("/companies");
  await page.getByRole("button", { name: "Add companies" }).click();
  await page.getByLabel("One company per line").fill(`Glassworks, https://jobs.ashbyhq.com/${board}`);
  await page.getByRole("button", { name: "Add company" }).click();
  await page.getByRole("link", { name: "1 open job" }).click();
  await page.getByRole("link", { name: "Glass Engineer" }).click();
  await page.waitForURL(/\/jobs\/[0-9a-f-]{36}/);
  return board;
}

const sent = async (page: Page, board: string) => (await page.request.get(`${ATS}/received/${board}`)).json();

test("the agent asks for a missing answer, then sends the application by itself", async ({ page }) => {
  test.setTimeout(120_000);
  const board = await setUp(page, "mira", "questions");
  await page.getByRole("button", { name: "Apply for me" }).click();
  await page.getByRole("button", { name: "Check and send" }).click();
  await expect(page.getByRole("heading", { name: "JobPilot needs your answer" })).toBeVisible({ timeout: 40_000 });
  expect(await sent(page, board)).toEqual([]);
  await page.getByLabel("What is your notice period?").fill("Six weeks");
  await expect(page.getByLabel("Use this answer for other applications too")).toBeChecked();
  await page.getByRole("button", { name: "Save and send the application" }).click();
  await expect(page.getByText("The website confirmed it on")).toBeVisible({ timeout: 40_000 });
  await expect(page.getByText("GE-4711", { exact: true })).toBeVisible();
  const [data, ...more] = await sent(page, board);
  expect(more).toEqual([]);
  expect(data).toMatchObject({ name: "Lena Hartwig", notice: "Six weeks" });
  expect(data.resume).toMatch(/\.pdf$/);

  await page.goto("/applications");
  await expect(page.getByRole("button", { name: "Applied 1" })).toBeVisible();
  await page.goto("/answers");
  await expect(page.getByText("Six weeks")).toBeVisible();
  await page.getByRole("button", { name: "Answer: How did you hear about this job?" }).click();
  await page.getByLabel("Answer", { exact: true }).fill("On your website");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("On your website")).toBeVisible();
});

test("a long name is split once, and kept in the profile", async ({ page }) => {
  test.setTimeout(120_000);
  const board = await setUp(page, "lena", "names", "Lena Sofia Hartwig");
  await page.getByRole("button", { name: "Apply for me" }).click();
  await page.getByRole("button", { name: "Check and send" }).click();
  await expect(page.getByLabel("First Name")).toHaveValue("Lena Sofia", { timeout: 40_000 });
  await expect(page.getByLabel("Last Name")).toHaveValue("Hartwig");
  await expect(page.getByText("You are asked only once.").first()).toBeVisible();
  await page.getByLabel("First Name").fill("Lena");
  await page.getByLabel("Last Name").fill("Sofia Hartwig");
  await page.getByLabel("Are you happy to work from our office").fill("Yes");
  await expect(page.getByLabel("Use this answer for other applications too")).toHaveCount(0);
  await page.getByRole("button", { name: "Save and send the application" }).click();
  await expect(page.getByText("The website confirmed it on")).toBeVisible({ timeout: 40_000 });
  expect((await sent(page, board))[0]).toMatchObject({ first: "Lena", last: "Sofia Hartwig" });
  await page.goto("/profile");
  await expect(page.getByLabel("Last name")).toHaveValue("Sofia Hartwig");
});

test("common answers are given once, and an emailed code goes in a box", async ({ page }) => {
  test.setTimeout(120_000);
  const board = await setUp(page, "ida", "code");
  const headers = { origin: "http://localhost:3100" };
  const now = await (await page.request.get("/api/profile")).json();
  const data = { base_version: now.version_no, preferences: { ...now.preferences, target_countries: ["DE"] } };
  expect((await page.request.patch("/api/profile", { headers, data })).ok()).toBeTruthy();
  const job = page.url();

  await page.goto("/applications");
  await page.getByRole("link", { name: "Answer them once" }).click();
  await expect(page.getByLabel("First name")).toHaveValue("Lena");
  await page.getByLabel("Phone number").fill("+49 151 2345678");
  await page.getByLabel("City you live in").fill("Berlin");
  await page.getByLabel("Country you live in").selectOption("DE");
  await page.getByLabel("Notice period").fill("60 days");
  await page.getByLabel("Earliest start date").fill("1 March");
  await page.getByLabel("How did you hear about the job?").fill("Company website");
  await page.getByLabel("Would you move for a job?").selectOption("true");
  await page.getByLabel("May you work in Germany?").selectOption("free");
  await page.getByLabel("Expected salary in Germany").fill("80000 EUR");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Everything here is answered")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy();
  await page.goto("/answers");
  await expect(page.getByText("80000 EUR")).toBeVisible();

  await page.goto(job);
  await page.getByRole("button", { name: "Apply for me" }).click();
  await page.getByRole("button", { name: "Check and send" }).click();
  await page.getByLabel("Code from Glassworks").fill("K7QX", { timeout: 40_000 });
  await page.getByRole("button", { name: "Enter code and send" }).click();
  await expect(page.getByText("The website confirmed it on")).toBeVisible({ timeout: 40_000 });
  expect(await sent(page, board)).toHaveLength(1);
});

test("the user solves the website's check in the app", async ({ page }) => {
  test.setTimeout(120_000);
  const board = await setUp(page, "noor", "check");
  await page.getByRole("button", { name: "Apply for me" }).click();
  await page.getByRole("button", { name: "Check and send" }).click();
  const picture = page.getByRole("img", { name: /The page that the agent has open/ });
  await expect(picture).toBeVisible({ timeout: 40_000 });
  expect(await sent(page, board)).toEqual([]);
  const box = (await picture.boundingBox())!;
  await picture.click({ position: { x: (box.width * 300) / 1100, y: (box.height * 300) / 900 } });
  await expect(page.getByText("The website confirmed it on")).toBeVisible({ timeout: 40_000 });
  expect(await sent(page, board)).toHaveLength(1);
});

test("automatic applying is off until it is switched on", async ({ page }) => {
  await signUp(page, uniqueEmail("ada"));
  await page.goto("/applications");
  await expect(page.getByText("Automatic applying is off.")).toBeVisible();
  await page.getByRole("link", { name: "How JobPilot applies" }).click();
  const on = page.getByLabel("Apply for the best matches by itself");
  await expect(on).not.toBeChecked();
  await expect(page.getByLabel("Confirm required statements for me")).not.toBeChecked();
  await on.check();
  await page.getByLabel("Most in 24 hours").fill("3");
  await page.getByRole("button", { name: "Save changes" }).click();
  // Without a resume it cannot apply for anything, and says so.
  await expect(page.getByText("Upload a resume first.")).toBeVisible();
});

test("a job says why automatic applying skips it", async ({ page }) => {
  await setUp(page, "uma", "plain");
  const job = page.url();
  const headers = { origin: "http://localhost:3100" };
  const now = await (await page.request.get("/api/profile")).json();
  const data = { base_version: now.version_no, preferences: { ...now.preferences, target_roles: ["Glass Engineer"] } };
  expect((await page.request.patch("/api/profile", { headers, data })).ok()).toBeTruthy();
  await page.reload();
  const note = page.getByRole("region", { name: "Automatic applying" });
  await expect(note.getByText("Automatic applying is off")).toBeVisible();
  await note.getByRole("link", { name: "How JobPilot applies" }).click();
  await page.getByLabel("Lowest match score").fill("100");
  await page.getByLabel("Jobs in countries where you need a visa").selectOption("any");
  await page.getByLabel("Apply for the best matches by itself").check();
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Changes saved")).toBeVisible();
  await page.goto(job);
  await expect(note.getByText("Automatic applying skips this job")).toBeVisible();
  await expect(note.getByRole("listitem").first()).toBeVisible();
  await page.goto("/applications/settings");
  await expect(page.getByLabel("Jobs in countries where you need a visa")).toHaveValue("any");
});
