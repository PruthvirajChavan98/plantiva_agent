import { test, expect } from "@playwright/test";

test.describe("widget happy path", () => {
  test("loads + opens panel + connects WS", async ({ page }) => {
    await page.goto("/widget/static/index.html");

    const toggle = page.getByRole("button", { name: /chat with plantiva/i });
    await expect(toggle).toBeVisible();
    await toggle.click();

    const dialog = page.getByRole("dialog", { name: /plantiva chat/i });
    await expect(dialog).toBeVisible();

    // WebSocket handshake completes → status becomes "Online".
    await expect(page.getByTestId("connection-status")).toHaveText("Online", {
      timeout: 10_000,
    });
  });

  test("sends a chat message and renders a reply", async ({ page }) => {
    await page.goto("/widget/static/index.html");
    await page.getByRole("button", { name: /chat with plantiva/i }).click();

    // Wait for ready.
    await expect(page.getByTestId("connection-status")).toHaveText("Online", {
      timeout: 10_000,
    });

    await page
      .getByRole("textbox", { name: "Message" })
      .fill("what do you have?");
    await page.getByRole("button", { name: /send message/i }).click();

    // User bubble appears immediately (optimistic).
    await expect(page.locator('[data-role="user"]')).toBeVisible();

    // Agent reply lands within the Groq budget.
    await expect(page.locator('[data-role="agent"]').first()).toBeVisible({
      timeout: 30_000,
    });
  });
});
