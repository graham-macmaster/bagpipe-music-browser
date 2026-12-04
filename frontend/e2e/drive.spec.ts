import { expect, test } from "@playwright/test";

import { DRIVE } from "../playwright.config";

test("rebuilds a page lost from Drive", async ({ page }, info) => {
  // Each browser has a page of its own to rebuild: the first exercise on it.
  const title = { desktop: "Exercise 00", tablet: "Exercise 04", phone: "Exercise 08" }[
    info.project.name
  ]!;
  await page.goto(DRIVE);
  await expect(page.getByText("Google Drive connected")).toBeAttached();
  await page.locator(".row").filter({ hasText: title }).click();
  await expect(page.getByText("This page is missing from Google Drive.")).toBeVisible();
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
  const sideways = () =>
    page.evaluate(() =>
      [...document.querySelectorAll("html, .list, .pane")].filter(
        (e) => e.scrollWidth > e.clientWidth + 1,
      ).length,
    );
  expect(await sideways()).toBe(0);
  await page.getByRole("button", { name: "Rebuild" }).click();
  const image = page.getByRole("img", { name: /Sheet music/ });
  await expect
    .poll(() => image.evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth))
    .toBeGreaterThan(0);
  await expect(page.getByRole("button", { name: "Rebuild" })).toHaveCount(0);
  const pdf = await page.request.get(
    DRIVE + (await page.getByRole("link", { name: "Open PDF" }).getAttribute("href"))!,
  );
  expect(pdf.headers()["content-type"]).toBe("application/pdf");
  expect(await sideways()).toBe(0);
});

test("a failed connection is seen without scrolling past the whole list", async ({ page }) => {
  await page.route("**/api/drive", (route) =>
    route.fulfill({ json: { configured: true, connected: false, can_manage: true } }),
  );
  await page.goto(`${DRIVE}/?drive=failed`);
  await expect(page.locator(".row").first()).toBeVisible();
  await expect(page.getByText("Could not connect Google Drive. Try again.")).toBeInViewport();
  await expect(page.getByRole("button", { name: "Connect Google Drive" })).toBeInViewport();
});
