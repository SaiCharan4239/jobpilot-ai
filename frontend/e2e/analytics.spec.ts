import { expect } from "@playwright/test";
import { signUp, uniqueEmail, test } from "./helpers";

const ATS = "http://127.0.0.1:8200";
const run = Math.random().toString(36).slice(2, 8);

test("analytics follow the applications and the open jobs", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  await signUp(page, uniqueEmail("nils"));
  await page.goto("/");
  await page.getByRole("link", { name: "Analytics" }).click();
  await expect(page.getByText("Once an application is sent, its results show here.")).toBeVisible();
  await expect(page.getByText("No open jobs yet.")).toBeVisible();

  const board = `numbers-${test.info().project.name}-${run}`;
  await page.request.put(`${ATS}/boards/${board}`, {
    data: ["Glass Engineer", "Lens Designer"].map((title, i) => ({
      id: `${board}-${i}`,
      title,
      location: "Berlin",
      address: { postalAddress: { addressCountry: "Germany" } },
      publishedAt: "2026-12-01T09:00:00.000+00:00",
      jobUrl: `https://jobs.ashbyhq.com/example/${board}-${i}`,
      applyUrl: `https://jobs.ashbyhq.com/example/${board}-${i}/apply`,
      descriptionHtml: "<p>Work with glass. We offer visa sponsorship for this role.</p>",
    })),
  });
  await page.goto("/companies");
  await page.getByRole("button", { name: "Add companies" }).click();
  await page.getByLabel("One company per line").fill(`Glassworks, https://jobs.ashbyhq.com/${board}`);
  await page.getByRole("button", { name: "Add company" }).click();
  await expect(page.getByRole("link", { name: "2 open jobs" })).toBeVisible();

  const headers = { origin: "http://localhost:3100" };
  const day = (back: number) => new Date(Date.now() - back * 86_400_000).toISOString().slice(0, 10);
  const entries = [
    ["Backend Engineer", "Fabrikam", "DE", 3, "applied"],
    ["Data Engineer", "Fabrikam", "DE", 40, "interview"],
    ["Platform Engineer", "Contoso Research and Development", "IN", 45, "rejected"],
    ["Data Analyst", "Tailspin", "NL", 200, "offer"],
  ] as const;
  for (const [title, company, country, back, stage] of entries) {
    const made = await page.request.post("/api/applications", { headers, data: { title, company, countries: [country], applied_on: day(back), stage } });
    expect(made.ok()).toBeTruthy();
  }

  await page.goto("/analytics");
  await expect(page.getByText("3 of 4 answered")).toBeVisible();
  await expect(page.getByText("2 of 4", { exact: true })).toBeVisible();
  const companies = page.getByRole("figure", { name: "Applications by company" });
  await expect(companies.locator(".recharts-bar-rectangle")).toHaveCount(3);
  await companies.locator(".recharts-bar-rectangle").first().hover();
  await expect(page.getByText("1 answered, 1 to an interview")).toBeVisible();
  await expect(page.getByRole("figure", { name: "Open jobs by sponsorship" })).toBeVisible();
  await page.getByText("Show by country").click();
  await expect(page.getByRole("row", { name: "Germany 2 2 0" })).toBeVisible();

  await page.getByLabel("Sent in").selectOption("3m");
  await expect(page.getByText("2 of 3 answered")).toBeVisible();
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(wide).toBeLessThanOrEqual(0);
  await page.getByRole("figure", { name: "Applications by status" }).scrollIntoViewIfNeeded();
  await page.locator("section", { hasText: "Where they stand" }).getByText("Show the numbers").click();
  await page.getByRole("link", { name: "Offer" }).click();
  await expect(page.getByRole("link", { name: "Data Analyst" })).toBeVisible();
  expect(errors).toEqual([]);
});
