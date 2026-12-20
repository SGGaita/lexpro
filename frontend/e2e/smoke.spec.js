// Smoke test: sign in → dashboard → open a new matter (issue #6).
const { test, expect } = require("@playwright/test");

const EMAIL = process.env.E2E_EMAIL || "e2e.associate@lexpro.test";
const PASSWORD = process.env.E2E_PASSWORD || "Smoke-Test-Pass-2027";

test("associate signs in, sees the dashboard and opens a matter", async ({ page }) => {
  // The Content-Security-Policy must not block anything the app needs.
  const violations = [];
  page.on("console", (m) => { if (/Content.Security.Policy/i.test(m.text())) violations.push(m.text()); });

  await page.goto("/login");
  await page.getByLabel("Email Address").fill(EMAIL);
  await page.getByLabel(/^Password/).fill(PASSWORD);
  await page.getByRole("button", { name: /Sign In/ }).click();

  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByText("Active Cases").first()).toBeVisible();

  // Session lives in httpOnly cookies, not in anything page scripts can read.
  const readable = await page.evaluate(() => document.cookie + JSON.stringify(window.localStorage));
  expect(readable).not.toContain("lexpro_access");
  expect(readable).not.toContain("lexpro_token");

  await page.goto("/cases");
  const title = `Smoke matter ${Date.now()}`;
  await page.getByRole("button", { name: "New Case" }).click();
  await page.getByLabel(/^Case Title/).fill(title);
  await page.getByRole("button", { name: "Open Case" }).click();

  await expect(page.getByText(title)).toBeVisible();
  await page.reload();
  await expect(page.getByText(title)).toBeVisible(); // saved on the server, not just in the page
  expect(violations).toEqual([]);

  const headers = (await page.request.get("/login")).headers();
  expect(headers["content-security-policy"]).toContain("frame-ancestors 'none'");
  expect(headers["x-frame-options"]).toBe("DENY");
});
