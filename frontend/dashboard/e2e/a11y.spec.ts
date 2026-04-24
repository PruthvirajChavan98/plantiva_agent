import { test, expect } from "./fixtures";
import AxeBuilder from "@axe-core/playwright";

test("login form has no critical a11y violations", async ({
  page,
  dashboardPath,
}) => {
  await page.goto(dashboardPath);
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  const critical = results.violations.filter(
    (v) => v.impact === "critical" || v.impact === "serious",
  );
  expect(
    critical,
    critical.map((v) => `${v.id}: ${v.help}`).join("\n"),
  ).toEqual([]);
});

test("authenticated dashboard has no critical a11y violations", async ({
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

  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  const critical = results.violations.filter(
    (v) => v.impact === "critical" || v.impact === "serious",
  );
  expect(
    critical,
    critical.map((v) => `${v.id}: ${v.help}`).join("\n"),
  ).toEqual([]);
});
