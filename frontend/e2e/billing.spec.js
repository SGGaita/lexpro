// Fee note lifecycle from the UI (issue #7): create → part-pay → pay → print → void.
const { test, expect } = require("@playwright/test");

const EMAIL = process.env.E2E_ACCOUNTS_EMAIL || "e2e.accounts@lexpro.test";
const PASSWORD = process.env.E2E_PASSWORD || "Smoke-Test-Pass-2027";

const statusChip = (scope, status) => scope.locator(".MuiChip-label").filter({ hasText: new RegExp(`^${status}$`) });

async function signIn(page) {
  await page.goto("/login");
  await page.getByLabel("Email Address").fill(EMAIL);
  await page.getByLabel(/^Password/).fill(PASSWORD);
  await page.getByRole("button", { name: /Sign In/ }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
}

async function raiseFeeNote(page, description) {
  await page.getByRole("button", { name: "New fee note" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Description").fill(description);
  await dialog.getByLabel("Hrs / qty").fill("2");
  await dialog.getByLabel("Rate").fill("10000");
  await expect(dialog.getByText(/23,200\.00/)).toBeVisible();           // 20,000 + 16% VAT
  await dialog.getByRole("button", { name: "Raise fee note" }).click();
  const drawer = page.locator(".MuiDrawer-paper");
  await expect(drawer.getByText(description)).toBeVisible();
  return drawer;
}

test("fee note: create, part-pay, pay in full, print, and void another", async ({ page }) => {
  await signIn(page);
  await page.goto("/billing");

  const drawer = await raiseFeeNote(page, `Advice on lease ${Date.now()}`);
  await expect(statusChip(drawer, "Pending")).toBeVisible();

  // Part payment by M-Pesa
  await drawer.getByLabel("Amount").fill("10000");
  await drawer.getByLabel("M-Pesa code").fill("QK7H2X9P");
  await drawer.getByRole("button", { name: "Record payment" }).click();
  await expect(statusChip(drawer, "Partial")).toBeVisible();
  await expect(drawer.getByText(/13,200\.00/).first()).toBeVisible();     // balance

  // Rest by bank transfer (amount defaults to the balance)
  await drawer.getByLabel("Method").click();
  await page.getByRole("option", { name: "Bank transfer" }).click();
  await drawer.getByLabel("Reference").fill("EFT-554");
  await drawer.getByRole("button", { name: "Record payment" }).click();
  await expect(statusChip(drawer, "Paid")).toBeVisible();
  await expect(drawer.getByRole("button", { name: "Void" })).toBeDisabled();  // can't void with payments

  // Print: the server returns a PDF, which opens in a new tab. (Headless browsers have no PDF
  // viewer, so check the response rather than the tab.)
  page.context().on("page", (tab) => tab.close().catch(() => {}));
  const [pdf] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith("/pdf")),
    drawer.getByRole("button", { name: "PDF / print" }).click(),
  ]);
  expect(pdf.status()).toBe(200);
  expect(pdf.headers()["content-type"]).toBe("application/pdf");
  expect((await pdf.body()).subarray(0, 4).toString()).toBe("%PDF");
  await drawer.getByRole("button", { name: "Close" }).click();

  // A second fee note, voided with a reason
  const second = await raiseFeeNote(page, `Duplicate note ${Date.now()}`);
  await second.getByRole("button", { name: "Void" }).click();
  await second.getByLabel("Reason").fill("Raised twice by mistake");
  await second.getByRole("button", { name: "Void fee note" }).click();
  await expect(second.getByText("Voided")).toBeVisible();
  await expect(statusChip(second, "Void")).toBeVisible();
  await second.getByRole("button", { name: "Close" }).click();

  await statusChip(page, "Void").first().click();                           // filter chip
  await expect(statusChip(page.locator("[role=button]"), "Void").first()).toBeVisible();

});
