import { expect, type Page, test } from "@playwright/test";

// The three browser projects share one library, so each uses its own list name and tidies up.
const rows = (page: Page) => page.getByRole("main").getByRole("listitem");

async function noSideways(page: Page) {
  const sideways = await page.evaluate(
    () =>
      [...document.querySelectorAll("html, .list, .pane")].filter(
        (e) => e.scrollWidth > e.clientWidth + 1,
      ).length,
  );
  expect(sideways).toBe(0);
}

async function openTune(page: Page, title: string) {
  await page.goto(`/?q=${encodeURIComponent(title)}`);
  await page.getByRole("button", { name: new RegExp(title) }).first().click();
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
}

async function deleteList(page: Page, name: string) {
  await page.goto("/?view=lists");
  await page.getByRole("main").getByRole("button", { name: new RegExp(name) }).click();
  page.once("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: "Delete list" }).click();
  await expect(page.getByRole("heading", { name: "Lists" })).toBeVisible();
}

test("stars a tune, builds and reorders a list, and keeps it across a reload", async (
  { page },
  info,
) => {
  const medley = `${info.project.name} medley`;

  await openTune(page, "Sample Reel");
  await page.getByRole("button", { name: "Add to Favorites" }).click();
  await expect(page.getByRole("button", { name: "Remove from Favorites" })).toBeVisible();
  await page.getByRole("button", { name: "Add to list" }).click();
  await page.getByRole("button", { name: "New list..." }).click();
  await page.getByRole("textbox", { name: "List name" }).fill(medley);
  await page.getByRole("button", { name: "Create and add" }).click();
  await expect(page.getByRole("checkbox", { name: medley })).toBeChecked();
  await noSideways(page);

  await openTune(page, "The Long March");
  await page.getByRole("button", { name: "Add to list" }).click();
  await page.getByRole("checkbox", { name: medley }).click();
  await expect(page.getByRole("checkbox", { name: medley })).toBeChecked();

  await page.goto("/?view=lists");
  await expect(page.getByRole("main").getByRole("button", { name: /Favorites/ })).toContainText(
    /\d+ tunes?/,
  );
  await page.getByRole("main").getByRole("button", { name: new RegExp(medley) }).click();
  await expect(page.getByRole("heading", { name: medley })).toBeVisible();
  await expect(rows(page)).toHaveCount(2);
  await expect(rows(page).nth(0)).toContainText("Sample Reel");
  await expect(rows(page).nth(1)).toContainText("The Long March");
  await noSideways(page);

  await page.getByRole("button", { name: "Move The Long March up" }).click();
  await expect(rows(page).nth(0)).toContainText("The Long March");
  await page.reload();
  await expect(rows(page).nth(0)).toContainText("The Long March");
  await expect(rows(page).nth(1)).toContainText("Sample Reel");

  await page.getByRole("main").getByRole("button", { name: "Sample Reel", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Sample Reel" })).toBeVisible();
  await page.getByRole("button", { name: "Back to the list" }).click();
  await expect(page.getByRole("heading", { name: medley })).toBeVisible();

  await page.getByRole("button", { name: "Remove Sample Reel" }).click();
  await expect(rows(page)).toHaveCount(1);

  await deleteList(page, medley);
  await expect(page.getByRole("main").getByRole("button", { name: new RegExp(medley) })).toHaveCount(0);

  // Leave the library as it was found.
  await openTune(page, "Sample Reel");
  await page.getByRole("button", { name: "Remove from Favorites" }).click();
  await expect(page.getByRole("button", { name: "Add to Favorites" })).toBeVisible();
});
