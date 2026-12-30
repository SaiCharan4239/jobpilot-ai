import { expect, test } from "@playwright/test";
import { signUp, uniqueEmail } from "./helpers";

test("an application is followed from sending to the interview", async ({ page }) => {
  await signUp(page, uniqueEmail("iris"));
  await page.goto("/applications");
  await expect(page.getByText("No applications yet.")).toBeVisible();
  for (const [title, company] of [["Data Engineer", "Fabrikam"], ["Glass Engineer", "Glassworks"]]) {
    await page.goto("/applications");
    await page.getByRole("button", { name: "Add application" }).click();
    await page.getByLabel("Job title", { exact: true }).fill(title);
    await page.getByLabel("Company", { exact: true }).fill(company);
    await page.getByRole("dialog").getByLabel("Country").selectOption("IN");
    await page.getByRole("button", { name: "Save application" }).click();
    await expect(page.getByRole("heading", { name: title })).toBeVisible();
    await expect(page.getByText("You sent it yourself on")).toBeVisible();
  }

  // An interview moves it on by itself.
  await page.getByRole("button", { name: "Add an interview or assessment" }).click();
  const soon = new Date(Date.now() + 3 * 86_400_000).toISOString().slice(0, 10);
  await page.getByLabel("Date", { exact: true }).fill(soon);
  await page.getByLabel("Time", { exact: true }).fill("14:30");
  await page.getByLabel("Who you talk to").fill("Jo Berg");
  await page.getByRole("button", { name: "Save appointment" }).click();
  await expect(page.getByText("With Jo Berg")).toBeVisible();
  await expect(page.getByLabel("Stage")).toHaveValue("interview");

  await page.getByRole("button", { name: "In a week" }).click();
  await page.getByLabel("What to do").fill("Thank Jo");
  await page.getByRole("button", { name: "Save follow-up" }).click();
  await expect(page.getByRole("button", { name: "Done, I followed up" })).toBeVisible();
  await page.getByLabel("Your notes").fill("Ask about the team");
  await page.getByRole("button", { name: "Save notes" }).click();
  await expect(page.getByText("Notes saved")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Your notes")).toHaveValue("Ask about the team");

  await page.goto("/");
  await expect(page.getByRole("link", { name: /Video interview, Glass Engineer/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Follow up, Glass Engineer/ })).toBeVisible();

  await page.goto("/applications");
  await page.getByRole("button", { name: "Interview 1" }).click();
  await expect(page.getByRole("link", { name: "Glass Engineer" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Data Engineer" })).toHaveCount(0);
  await page.getByRole("button", { name: "All 2" }).click();
  await page.getByLabel("Job title or company").fill("fabri");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByRole("link", { name: "Glass Engineer" })).toHaveCount(0);
  await page.getByRole("link", { name: "Data Engineer" }).click();

  await page.getByLabel("Stage").selectOption("rejected");
  await page.getByLabel("Comment for the history").fill("Position was filled");
  await page.getByRole("button", { name: "Save progress" }).click();
  await expect(page.getByText("Position was filled")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Follow-up" })).toHaveCount(0);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(wide).toBeLessThanOrEqual(0);
  await page.getByRole("button", { name: "Delete" }).click();
  await page.getByRole("button", { name: "Delete the application" }).click();
  await expect(page.getByRole("button", { name: "All 1" })).toBeVisible();
});
