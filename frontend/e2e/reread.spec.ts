import { expect, test } from "@playwright/test";

import { DRIVE } from "../playwright.config";

test("flags a tune, reads its page again and accepts", async ({ page }, info) => {
  // A page of its own for each browser.
  const title = { desktop: "Exercise 12", tablet: "Exercise 16", phone: "Sample Reel" }[
    info.project.name
  ]!;
  const sideways = () =>
    page.evaluate(
      () =>
        [...document.querySelectorAll("html, .list, .pane")].filter(
          (e) => e.scrollWidth > e.clientWidth + 1,
        ).length,
    );
  const toList = async () => {
    const back = page.getByRole("button", { name: "Back to results" });
    if (await back.isVisible()) await back.click();
  };
  await page.goto(DRIVE);
  await page.locator(".row").filter({ hasText: title }).first().click();
  await page.getByRole("button", { name: "This is wrong" }).click();
  await page.getByLabel("What is wrong? (optional)").fill(`wrong on ${info.project.name}`);
  await page.getByRole("button", { name: "Mark as wrong" }).click();
  await expect(page.getByText(`Marked as wrong: wrong on ${info.project.name}`)).toBeVisible();
  await toList();

  await page.goto(`${DRIVE}/?view=flagged`);
  const card = page.getByRole("listitem").filter({ hasText: `wrong on ${info.project.name}` });
  await expect(card).toBeVisible();
  // Only this browser's page: the others run against the same library.
  for (const box of await page.getByRole("checkbox").all()) await box.uncheck();
  await card.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Read 1 page again" }).click();
  await expect(page.getByText(/to pay for, about \$/)).toBeVisible();
  await page.getByRole("button", { name: "Start reading" }).click();
  await expect(page.getByText("Reading has started.")).toBeVisible();

  const source = (await card.locator("strong").textContent())!.split(",")[0]!;
  const waiting = page.getByRole("button", { name: `${source}, page 1` });
  await expect(async () => {
    await page.goto(`${DRIVE}/?view=review`);
    await expect(waiting).toBeVisible({ timeout: 1000 });
  }).toPass({ timeout: 30_000 });
  await waiting.click();
  await expect(page.locator(".differences")).toContainText("Fresh Tune 1");
  for (const name of ["Page 1 now", "Page 1 as read again"]) {
    const image = page.getByRole("figure", { name }).locator("img");
    await expect
      .poll(() => image.evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth))
      .toBeGreaterThan(0);
  }
  expect(await sideways()).toBe(0);
  await page.getByRole("button", { name: "Accept" }).click();
  await expect(page.getByRole("heading", { name: "To review", exact: true })).toBeVisible();
  await expect(waiting).toHaveCount(0);
  await toList();
  await page.getByRole("searchbox").fill("Fresh Tune");
  await expect(page.locator(".row").filter({ hasText: "Fresh Tune 1" }).first()).toBeVisible();
  // Accepting clears the page's marks.
  const flags = await page.request.get(`${DRIVE}/api/flags`);
  expect(JSON.stringify(await flags.json())).not.toContain(`wrong on ${info.project.name}`);
});
