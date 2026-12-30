import { expect, type Page } from "@playwright/test";
import { signUp, uniqueEmail, test } from "./helpers";

// Invented jobs, served by fake-ats.mjs.
const job = (id: string, title: string, more = {}) => ({
  id,
  title,
  location: "Berlin",
  address: { postalAddress: { addressCountry: "Germany" } },
  employmentType: "FullTime",
  workplaceType: "Hybrid",
  publishedAt: "2026-12-01T09:00:00.000+00:00",
  jobUrl: `https://jobs.ashbyhq.com/example/${id}`,
  descriptionHtml: `<p>About ${title}</p><h2>Requirements</h2><ul><li>3 years of experience in the job</li></ul><img src=x onerror="document.title='attacked'">`,
  ...more,
});

async function setBoard(page: Page, token: string, jobs: object[]) {
  const response = await page.request.put(`http://localhost:8200/boards/${token}`, { data: jobs });
  expect(response.ok()).toBeTruthy();
}

test.beforeEach(({ page }) => {
  page.on("pageerror", (error) => {
    throw error;
  });
});

test("follow five companies and find jobs for three roles", async ({ page }) => {
  const id = Math.random().toString(36).slice(2, 8);
  const titles = ["Senior Backend Engineer", "Data Analyst", "Product Designer", "Office Manager", "Back-End Engineer"];
  const boards = titles.map((_, i) => `northwind${i}-${id}`);
  for (const [i, title] of titles.entries()) await setBoard(page, boards[i], [job(`${id}-${i}`, title)]);

  await signUp(page, uniqueEmail("mara"));
  await page.goto("/preferences");
  await page.getByLabel("Target roles").fill("Backend Engineer, Data Analyst, Product Designer,");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Job preferences saved").or(page.getByText("Saved")).first()).toBeVisible();

  await page.goto("/jobs");
  await page.getByRole("link", { name: "Choose companies" }).click();
  await page.getByRole("button", { name: "Add companies" }).click();
  const lines = boards.map((b, i) => (i === 4 ? "Harbor Care" : `Northwind ${i}, https://jobs.ashbyhq.com/${b}`));
  await setBoard(page, "harborcare", [job(`h-${id}`, titles[4])]);
  await page.getByLabel("One company per line").fill(["name,url", ...lines].join("\n"));
  await page.getByRole("button", { name: "Add 5 companies" }).click();
  await expect(page.getByRole("link", { name: "1 open job" })).toHaveCount(4);

  // Found by name only, so it has to be confirmed. All platforms are tried, which takes a while.
  await expect(page.getByText("Confirm the job board")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("1 open job, such as Back-End Engineer")).toBeVisible();
  await page.getByRole("button", { name: "This is the one" }).click();
  await expect(page.getByRole("link", { name: "1 open job" })).toHaveCount(5);

  await page.getByRole("link", { name: "Jobs", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "5 jobs" })).toBeVisible();
  await page.getByLabel("Fits my preferences").check();
  await expect(page.getByRole("status").filter({ hasText: "4 jobs" })).toBeVisible();
  await expect(page.getByText("Office Manager")).toBeHidden();
  await page.getByLabel("Title, city or department").fill("backend");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "2 jobs" })).toBeVisible();

  await page.getByRole("link", { name: /Senior Backend Engineer/ }).click();
  await expect(page.getByRole("heading", { name: "Requirements" })).toBeVisible();
  await expect(page.getByText("3 years or more")).toBeVisible();
  await expect(page).not.toHaveTitle("attacked");
  await expect(page.getByRole("link", { name: "View on Ashby" })).toHaveAttribute("href", `https://jobs.ashbyhq.com/example/${id}-0`);
});

test("new and closed jobs show up after a check", async ({ page }) => {
  const board = `fjord-${Math.random().toString(36).slice(2, 8)}`;
  await setBoard(page, board, [job("1", "Barista"), job("2", "Baker")]);
  await signUp(page, uniqueEmail("noor"));
  await page.goto("/companies");
  await page.getByRole("button", { name: "Add companies" }).click();
  await page.getByLabel("One company per line").fill(`https://jobs.ashbyhq.com/${board}\nBig Corp, https://big.wd3.myworkdayjobs.com/en-US/careers\nPlain Tables, https://tables.example/`);
  await page.getByRole("button", { name: "Add 3 companies" }).click();
  await expect(page.getByRole("link", { name: "2 open jobs" })).toBeVisible();
  await expect(page.getByRole("link", { name: "1 open job" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Workday job board" })).toBeVisible();
  await expect(page.getByText("The site could not be reached.")).toBeVisible();

  await setBoard(page, board, [job("1", "Barista"), job("3", "Cook")]);
  await page.goto("/jobs");
  await page.getByRole("button", { name: "Check for new jobs" }).click();
  await expect(page.getByText("Search finished. 1 new job.")).toBeVisible();
  await expect(page.getByRole("link", { name: /Cook/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Baker/ })).toBeHidden();
  await page.getByLabel("Status").selectOption("closed");
  await page.getByRole("link", { name: /Baker/ }).click();
  await expect(page.getByText("no longer on the company's job board")).toBeVisible();
  await expect(page.getByRole("link", { name: "View on Ashby" })).toBeHidden();

  await page.goto("/companies");
  await page.getByRole("button", { name: `Edit ${board}` }).click();
  await page.getByLabel("Category").fill("Dream job");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Dream job", { exact: true })).toBeVisible();
  await page.getByLabel(`Include ${board} in searches`).uncheck();
  await expect(page.getByLabel(`Include ${board} in searches`)).not.toBeChecked();
  await page.getByRole("button", { name: `Remove ${board}` }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Remove" }).click();
  await expect(page.getByRole("heading", { name: board })).toBeHidden();
  await page.goto("/jobs");
  await expect(page.getByRole("status").filter({ hasText: "1 job" })).toBeVisible(); // of Big Corp
});

test("scores explain themselves, and restrictions stay visible", async ({ page }) => {
  const board = `lumen-${Math.random().toString(36).slice(2, 8)}`;
  const needs = "<h2>Requirements</h2><ul><li>3 years of experience with Python and SQL</li><li>Kafka</li></ul>";
  await setBoard(page, board, [
    job("1", "Backend Engineer", { descriptionHtml: `${needs}<p>We offer visa sponsorship.</p>` }),
    job("2", "Senior Backend Engineer", { descriptionHtml: `${needs}<p>We are unable to sponsor visas for this role.</p>` }),
  ]);
  await signUp(page, uniqueEmail("ines"));
  await page.request.patch("/api/profile", {
    headers: { origin: "http://localhost:3100" },
    data: {
      base_version: 1,
      personal: { headline: "Backend Engineer", total_experience_years: 5 },
      skills: { technical: ["Python", "SQL"], functional: [] },
      work_authorization: { country_of_residence: "BR", authorized_countries: ["BR"], requires_sponsorship: "yes" },
      preferences: { target_roles: ["Backend Engineer"], target_countries: ["DE"] },
    },
  });
  await page.goto("/companies");
  await page.getByRole("button", { name: "Add companies" }).click();
  await page.getByLabel("One company per line").fill(`Lumen, https://jobs.ashbyhq.com/${board}`);
  await page.getByRole("button", { name: "Add company" }).click();
  await expect(page.getByRole("link", { name: "2 open jobs" })).toBeVisible();

  await page.goto("/visa");
  await expect(page.getByRole("button", { name: "1 Confirmed" })).toBeVisible();
  await page.getByRole("button", { name: "1 Not available" }).click();
  await page.getByRole("link", { name: /Senior Backend Engineer/ }).click();
  await expect(page.getByRole("heading", { name: "This job is not open to you" })).toBeVisible();
  await expect(page.getByText("“We are unable to sponsor visas for this role.”")).toBeVisible();
  await expect(page.getByText("2 of 3 skills asked for")).toBeVisible();

  await page.goto("/jobs");
  await page.getByLabel("Can I apply?").selectOption("needs_sponsorship");
  await expect(page.getByRole("status").filter({ hasText: "1 job" })).toBeVisible();
  await expect(page.getByText("Sponsorship confirmed")).toBeVisible();

  await page.goto("/preferences");
  await page.getByLabel("Skills", { exact: true }).fill("55");
  await expect(page.getByText("Total: 125. It has to be 100.")).toBeVisible();
  await page.getByLabel("Experience", { exact: true }).fill("0");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Changes saved")).toBeVisible();
});
