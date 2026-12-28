import { expect, test } from "@playwright/test";
import { signUp, uniqueEmail } from "./helpers";

const HEADERS = { origin: "http://localhost:3100" };

test("a tailored resume is used only after approval", async ({ page }) => {
  page.on("pageerror", (error) => {
    throw error;
  });
  const board = `quill-${Math.random().toString(36).slice(2, 8)}`;
  await page.request.put(`http://localhost:8200/boards/${board}`, {
    data: [
      {
        id: "1",
        title: "Backend Engineer",
        location: "Berlin",
        jobUrl: "https://jobs.ashbyhq.com/example/1",
        descriptionHtml: "<h2>Requirements</h2><ul><li>Kafka and PostgreSQL</li><li>Terraform</li></ul>",
      },
    ],
  });
  await signUp(page, uniqueEmail("lea"));
  await page.goto("/resumes");
  await page.locator("input[type=file]").first().setInputFiles("e2e/sample-resume.pdf");
  await expect(page.getByLabel("Full name")).toBeVisible();
  const [resume] = await (await page.request.get("/api/resumes")).json();
  const saved = await page.request.put(`/api/resumes/${resume.id}/content`, {
    headers: HEADERS,
    data: {
      base_version: 1,
      content: {
        full_name: "Lea Example",
        skills: ["Python", "PostgreSQL"],
        experience: [
          { title: "Engineer", company: "Acme", highlights: ["Wrote the documentation", "Moved batch jobs to Kafka"] },
        ],
      },
    },
  });
  expect(saved.ok()).toBeTruthy();
  await page.goto("/companies");
  await page.getByRole("button", { name: "Add companies" }).click();
  await page.getByLabel("One company per line").fill(`Quill, https://jobs.ashbyhq.com/${board}`);
  await page.getByRole("button", { name: "Add company" }).click();
  await page.getByRole("link", { name: "1 open job" }).click();
  await page.getByRole("link", { name: /Backend Engineer/ }).click();

  // Shortlisted without a choice, the job shows up among the open tasks.
  await page.getByRole("button", { name: "Shortlist" }).click();
  await expect(page.getByRole("button", { name: "On your shortlist" })).toBeVisible();
  await page.goto("/");
  await page.getByRole("link", { name: /Choose a resume for Backend Engineer, Quill/ }).click();

  await page.getByRole("button", { name: /Show me the suggestions first/ }).click();
  await expect(page.getByText("2 suggestions need your decision.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve this resume" })).toBeDisabled();
  await expect(page.getByText("We never add these.")).toBeVisible();
  await page.getByRole("listitem", { name: "Skills, New order" }).getByRole("button", { name: "Accept" }).click();
  await page.getByRole("listitem", { name: "Engineer, Acme, New order" }).getByRole("button", { name: "Reject" }).click();
  const draft = page.waitForEvent("download");
  await page.getByRole("link", { name: "PDF" }).click();
  expect((await draft).suggestedFilename()).toBe("Resume draft.pdf");
  await page.goto("/");
  await expect(page.getByRole("link", { name: /Approve a resume for Backend Engineer/ })).toBeVisible();
  await page.getByRole("link", { name: /Approve a resume/ }).click();
  await page.getByRole("button", { name: "Approve this resume" }).click();

  await expect(page.getByRole("heading", { name: "Your resume for this job" })).toBeVisible();
  await page.getByRole("link", { name: "Quill: Backend Engineer" }).click();
  await expect(page.getByText("Made from")).toBeVisible();
  await expect(page.getByRole("button", { name: "Make main resume" })).toBeHidden();

  // An edit is not used for the job until it is approved too.
  await page.getByLabel("Headline").fill("Backend Engineer");
  await page.getByRole("button", { name: "Save as new version" }).click();
  await expect(page.getByText("Saved as version 2")).toBeVisible();
  await page.getByRole("link", { name: "Open the job" }).click();
  await expect(page.getByText("This job still uses version 1.")).toBeVisible();
  await page.getByRole("button", { name: "Approve version 2" }).click();
  await expect(page.getByText(", version 2.")).toBeVisible();

  await page.goto("/resumes");
  await expect(page.getByRole("heading", { name: "Made for a job" })).toBeVisible();
  await page.goto("/jobs");
  await page.getByLabel("On my shortlist").check();
  await expect(page.getByText("Resume approved")).toBeVisible();
});
