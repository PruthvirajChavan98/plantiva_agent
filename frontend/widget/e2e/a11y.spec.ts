import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

test("widget panel has zero serious or critical a11y violations", async ({
  page,
}) => {
  await page.goto("/widget/static/index.html");
  await page.getByRole("button", { name: /chat with plantiva/i }).click();
  await expect(
    page.getByRole("dialog", { name: /plantiva chat/i }),
  ).toBeVisible();

  const results = await new AxeBuilder({ page })
    .include(".plantiva-widget")
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();

  const serious = results.violations.filter(
    (v) => v.impact === "critical" || v.impact === "serious",
  );
  if (serious.length > 0) {
    console.error(
      "A11y violations:",
      serious.map((v) => `${v.id}: ${v.help}`).join("\n"),
    );
  }
  expect(serious).toEqual([]);
});
