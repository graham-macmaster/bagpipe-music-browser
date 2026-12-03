import { expect, test } from "@playwright/test";

import { LOCKED } from "../playwright.config";

test("asks for the passcode, once", async ({ page }) => {
  await page.goto(LOCKED);
  const field = page.getByLabel("Passcode");
  await expect(page.locator(".row")).toHaveCount(0);
  await field.fill("wrong one");
  await field.press("Enter");
  await expect(page.getByRole("alert")).toHaveText("Wrong passcode");
  await field.fill("open sesame");
  await field.press("Enter");
  await expect(page.locator(".row").first()).toBeVisible();
  await page.reload();
  await expect(page.locator(".row").first()).toBeVisible();
  await expect(field).toHaveCount(0);
  // The sheet images and PDF go through the same cookie.
  await page.locator(".row").first().click();
  await expect
    .poll(() =>
      page
        .getByRole("img", { name: /Sheet music/ })
        .first()
        .evaluate((i: HTMLImageElement) => i.naturalWidth),
    )
    .toBeGreaterThan(0);
});
