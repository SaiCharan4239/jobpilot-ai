import { expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { emailedLink, PASSWORD, signUp, uniqueEmail, test } from "./helpers";

const RESUME = join(__dirname, "sample-resume.pdf"); // a fictional person

test.beforeEach(({ page }) => {
  page.on("pageerror", (error) => {
    throw error;
  });
});

test("new user: sign up, upload a resume, review it, complete the profile", async ({ page }) => {
  await signUp(page, uniqueEmail("ana"));

  await page.goto("/resumes");
  const large = { name: "scan.pdf", mimeType: "application/pdf", buffer: Buffer.alloc(6 * 1024 * 1024) };
  await page.locator("input[type=file]").setInputFiles(large);
  await expect(page.getByText("The file is larger than 5 MB.")).toBeVisible();
  await page.locator("input[type=file]").setInputFiles(RESUME);
  await expect(page.getByText("This is what we read from your resume")).toBeVisible();
  await expect(page.getByLabel("Employer").first()).toHaveValue("Northwind Pay");

  await page.getByLabel("Headline").fill("Staff Engineer");
  await page.getByRole("button", { name: "Save as new version" }).click();
  await expect(page.getByLabel("Version")).toHaveValue("2");
  // The first version still says what the file says.
  await page.getByLabel("Version").selectOption("1");
  await expect(page.getByLabel("Headline")).toHaveValue("Senior Backend Engineer");
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "Original file" }).click(),
  ]);
  expect(readFileSync(await file.path())).toEqual(readFileSync(RESUME));
  await page.getByLabel("Version").selectOption("2");
  await expect(page.getByLabel("Headline")).toHaveValue("Staff Engineer");

  await page.getByRole("button", { name: "Copy to profile" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Copy to profile" }).click();
  await expect(page.getByText("Profile updated")).toBeVisible();

  await page.goto("/profile");
  await expect(page.getByLabel("Full name")).toHaveValue("Ana Kovac");
  await expect(page.getByLabel("Current job title")).toHaveValue("Staff Engineer");
  await page.getByLabel("Current location").fill("Berlin");
  await page.getByLabel("Portfolio website").fill("not a site");
  await page.getByLabel("Country of residence").selectOption("DE");
  await page.getByLabel("Do you need visa sponsorship?").selectOption("depends");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Enter a web address").first()).toBeVisible();
  await page.getByLabel("Portfolio website").fill("ana.example.com");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("You have unsaved changes")).toBeHidden();

  await page.goto("/preferences");
  await page.getByLabel("Target roles").fill("Backend Engineer, Data Engineer,");
  await page.getByLabel("Target countries").fill("Netherlands");
  await page.getByLabel("Target countries").fill("sg");
  await page.getByLabel("Target countries").press("Enter");
  await page.getByLabel("Remote").check();
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("You have unsaved changes")).toBeHidden();

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Your profile is ready, Ana Kovac" })).toBeVisible();
  await expect(page.getByText("Netherlands, Singapore")).toBeVisible();
});

test("a new reading corrects the profile, and keeps what was typed", async ({ page }) => {
  await signUp(page, uniqueEmail("lena"));
  await page.goto("/resumes");
  await page.locator("input[type=file]").setInputFiles(join(__dirname, "one-page-resume.pdf"));
  await expect(page.getByLabel("Team or client").first()).toHaveValue("Cold Chain Programme (Retail)");
  await expect(page.getByLabel("Group", { exact: true }).first()).toHaveValue("Planning & Logistics");
  await expect(page.getByRole("heading", { name: "COMMUNITY WORK" })).toBeVisible();
  await page.getByLabel("Location").first().fill("Graz, Styria");
  await page.getByRole("button", { name: "Save as new version" }).click();
  await expect(page.getByLabel("Version")).toHaveValue("2");
  await page.getByRole("button", { name: "Copy to profile" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Copy to profile" }).click();
  await expect(page.getByText("Profile updated")).toBeVisible();

  // The same file once more: the edit made here goes into a version of its own.
  await page.locator("input[type=file]").setInputFiles(join(__dirname, "one-page-resume.pdf"));
  await expect(page.getByLabel("Version")).toHaveValue("4");
  await expect(page.getByLabel("Location").first()).toHaveValue("Graz, Styria");
  await expect(page.getByText("Kept what you typed for Location")).toBeVisible();

  await page.getByLabel("Version").selectOption("3");
  await expect(page.getByLabel("Location").first()).toHaveValue("Graz, Austria");
  await page.getByRole("button", { name: "Copy to profile" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("You typed this")).toBeVisible();
  await expect(dialog.getByLabel("Location")).not.toBeChecked();
  await expect(dialog.getByRole("button", { name: "Copy to profile" })).toBeDisabled();
});

test("profile history can be restored", async ({ page }) => {
  await signUp(page, uniqueEmail("history"));
  await page.goto("/profile");
  for (const name of ["First Name", "Second Name"]) {
    await page.getByLabel("Full name").fill(name);
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("You have unsaved changes")).toBeHidden();
  }
  await page.getByRole("button", { name: "History" }).click();
  await page.getByRole("listitem").filter({ hasText: "Version 2" }).getByRole("button", { name: "Restore" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Restore" }).click();
  await expect(page.getByLabel("Full name")).toHaveValue("First Name");
});

test("two people in two browsers see only their own data", async ({ page, browser }) => {
  await signUp(page, uniqueEmail("ana"));
  await page.goto("/resumes");
  await page.locator("input[type=file]").setInputFiles(RESUME);
  await expect(page.getByLabel("Employer").first()).toHaveValue("Northwind Pay");
  const address = page.url();

  const other = await (await browser.newContext()).newPage();
  await signUp(other, uniqueEmail("ben"));
  await other.goto(address);
  await expect(other.getByRole("heading", { name: "Resume not found" })).toBeVisible();
  await other.goto("/resumes");
  await expect(other.getByText("Upload your first resume")).toBeVisible();
});

test("password reset, logout and protected pages", async ({ page }) => {
  const email = uniqueEmail("reset");
  await page.goto("/profile");
  await expect(page).toHaveURL(/\/login$/);
  await signUp(page, email);
  await page.goto("/forgot-password");
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Send link" }).click();
  await page.goto(await emailedLink(email, "reset-password"));
  await page.getByLabel("New password").fill("a brand new password");
  await page.getByRole("button", { name: "Save password" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByText("The email or password is not correct.")).toBeVisible();
  await page.getByLabel("Password").fill("a brand new password");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("heading", { name: "Set up your job search" })).toBeVisible();
  await page.getByRole("button", { name: "Log out" }).filter({ visible: true }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.goto("/");
  await expect(page).toHaveURL(/\/login$/);
});

test("no page scrolls sideways", async ({ page }) => {
  await signUp(page, uniqueEmail("layout"));
  for (const path of ["/", "/profile", "/resumes", "/preferences", "/settings"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow, path).toBeLessThanOrEqual(0);
  }
});
