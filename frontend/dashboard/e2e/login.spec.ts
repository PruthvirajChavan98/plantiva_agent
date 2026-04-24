import { test, expect } from "./fixtures";

test("unknown credentials surface a visible error", async ({
  page,
  dashboardPath,
}) => {
  await page.goto(dashboardPath);
  await page.getByLabel("Username").fill("nope");
  await page.getByLabel("Password").fill("definitely-not-the-password");
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.getByRole("alert")).toContainText(
    /invalid username or password/i,
  );
});

test("valid credentials land on the Operations tab", async ({
  page,
  dashboardPath,
  staffUser,
  staffPassword,
}) => {
  await page.goto(dashboardPath);
  await page.getByLabel("Username").fill(staffUser);
  await page.getByLabel("Password").fill(staffPassword);
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(
    page.getByRole("tab", { name: /operations/i }),
  ).toBeVisible({ timeout: 10_000 });
  await expect(
    page.getByRole("heading", { name: /operations/i }),
  ).toBeVisible();
});
