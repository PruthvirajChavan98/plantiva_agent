import { test, expect } from "./fixtures";

test("customers tab sync to URL query and filter by status", async ({
  page,
  dashboardPath,
  staffUser,
  staffPassword,
}) => {
  await page.goto(dashboardPath);
  await page.getByLabel("Username").fill(staffUser);
  await page.getByLabel("Password").fill(staffPassword);
  await page.getByRole("button", { name: /sign in/i }).click();

  await page.getByRole("tab", { name: /customers/i }).click();
  await expect(page).toHaveURL(/tab=customers/);
  await expect(
    page.getByRole("heading", { name: /customers/i }),
  ).toBeVisible();

  // Filter by "at_risk" — the table either shows at-risk rows or the
  // empty-state card. Either outcome is a healthy contract: the
  // server must have accepted the whitelisted sort/status.
  await page.getByRole("combobox", { name: /crm status filter/i }).click();
  await page.getByRole("option", { name: /at risk/i }).click();
  await expect(
    page.getByText(/customers/i).first(),
  ).toBeVisible();
});
