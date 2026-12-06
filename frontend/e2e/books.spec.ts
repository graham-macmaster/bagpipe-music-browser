import { expect, type Page, test } from "@playwright/test";

const shown = (page: Page, number: number) =>
  page.getByRole("img", { name: `Page ${number} of Example Collection` });

/** The whole page and the buttons that turn it are on screen at once. */
async function fits(page: Page, number: number) {
  const image = shown(page, number);
  await expect(image).toBeVisible();
  await expect.poll(() => image.evaluate((e: HTMLImageElement) => e.naturalWidth)).toBeGreaterThan(0);
  await expect(image).toBeInViewport({ ratio: 0.99 });
  await expect(page.getByRole("button", { name: "Next" })).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole("button", { name: "Random page" })).toBeInViewport({ ratio: 1 });
  const box = (await image.boundingBox())!;
  const size = await image.evaluate((e: HTMLImageElement) => e.naturalWidth / e.naturalHeight);
  expect(box.width / box.height).toBeCloseTo(size, 1);
  const sideways = await page.evaluate(
    () =>
      [...document.querySelectorAll("html, .list, .pane")].filter(
        (e) => e.scrollWidth > e.clientWidth + 1,
      ).length,
  );
  expect(sideways).toBe(0);
}

test("leafs through a book, opens a tune and comes back", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Books" }).click();
  await page.getByRole("main").getByRole("button", { name: /Example Collection/ }).click();
  await fits(page, 1);
  await page.getByRole("button", { name: "Next" }).click();
  await page.getByRole("button", { name: "Next" }).click();
  await fits(page, 3);
  await expect(page.getByRole("main").getByText("(printed 13)")).toBeVisible();

  // A swipe turns the page, even one that starts on a tune.
  const region = (await page.getByRole("main").getByRole("button", { name: "Book Air" }).boundingBox())!;
  const y = region.y + region.height / 2;
  await page.mouse.move(region.x + region.width * 0.8, y);
  await page.mouse.down();
  await page.mouse.move(region.x + region.width * 0.2, y, { steps: 5 });
  await page.mouse.up();
  await fits(page, 4);

  await page.getByRole("main").getByRole("button", { name: "The Long March" }).click();
  await expect(page.getByRole("heading", { name: "The Long March" })).toBeVisible();
  await page.getByRole("button", { name: "Back to the book" }).click();
  await fits(page, 4);
  await page.reload();
  await fits(page, 4);

  await page.getByRole("spinbutton", { name: "Page" }).fill("7");
  await page.keyboard.press("Enter");
  await fits(page, 7);
  await page.getByRole("main").getByRole("button", { name: "Sample Reel" }).click();
  await page.getByRole("button", { name: "Open in book" }).click();
  await fits(page, 7);
});
