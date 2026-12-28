import { expect, type Page } from "@playwright/test";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

export const PASSWORD = "correct horse battery";
export const uniqueEmail = (name: string) => `${name}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}@example.com`;

/** Link in the newest email to this address, from the server's development outbox. */
export async function emailedLink(to: string, page: string): Promise<string> {
  const folder = join(process.env.E2E_DIR!, "outbox");
  let link = "";
  await expect
    .poll(() => {
      try {
        const mails = readdirSync(folder).sort().map((f) => readFileSync(join(folder, f), "utf8"));
        const mail = mails.filter((m) => m.includes(`To: ${to}`)).at(-1) ?? "";
        // Undo quoted-printable line breaks and "=3D".
        const text = mail.replace(/=\r?\n/g, "").replace(/=3D/g, "=");
        link = text.match(new RegExp(`http://localhost:3100(/${page}\\?token=[\\w-]+)`))?.[1] ?? "";
      } catch {
        link = "";
      }
      return link;
    })
    .not.toBe("");
  return link;
}

export async function signUp(page: Page, email: string) {
  await page.goto("/register");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("New password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await page.goto(await emailedLink(email, "verify"));
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Confirm and log in" }).click();
  await expect(page.getByRole("heading", { name: "Set up your job search" })).toBeVisible();
}
