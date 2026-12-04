import { expect, test } from "@playwright/test";

import { DRIVE } from "../playwright.config";

/** Google's picker, which at once picks the one file given. */
const picker = (id: string) => `
  window.gapi = { load: (_, done) => done() };
  window.google = { picker: {
    Feature: { MULTISELECT_ENABLED: "multi" },
    DocsViewMode: { LIST: "list" },
    DocsView: function () {
      this.setMimeTypes = this.setIncludeFolders = this.setParent = this.setMode = () => this;
      this.setOwnedByMe = this.setEnableDrives = () => this;
    },
    PickerBuilder: function () {
      const self = {
        addView: () => self, enableFeature: () => self, setOAuthToken: () => self,
        setDeveloperKey: () => self, setAppId: () => self, setOrigin: () => self,
        setCallback: (callback) => ((self.callback = callback), self),
        build: () => ({ setVisible: () =>
          self.callback({ action: "picked", docs: [{ id: "${id}" }] }) }),
      };
      return self;
    },
  } };
`;

test("adds a file from Drive and finds its tune", async ({ page }, info) => {
  const name = `New ${info.project.name} tunes.pdf`;
  await page.route("https://apis.google.com/js/api.js", (route) =>
    route.fulfill({
      contentType: "text/javascript",
      body: picker(`pick-${info.project.name}`),
    }),
  );
  const sideways = () =>
    page.evaluate(
      () =>
        [...document.querySelectorAll("html, .list, .pane")].filter(
          (e) => e.scrollWidth > e.clientWidth + 1,
        ).length,
    );
  await page.goto(DRIVE);
  await page.getByRole("button", { name: "Add music" }).click();
  await page.getByRole("button", { name: "Choose from Google Drive" }).click();
  await expect(page.getByText("2 pages, about $")).toBeVisible();
  expect(await sideways()).toBe(0);
  const limit = page.getByLabel("Spending limit ($)");
  await limit.press("ArrowUp");
  await expect(limit).toHaveValue("11");
  await limit.press("ArrowDown");
  await limit.press("ArrowDown");
  await expect(limit).toHaveValue("9");
  // All the way down and back up stays on whole dollars.
  await limit.fill("2");
  for (let i = 0; i < 3; i++) await limit.press("ArrowDown");
  await expect(page.getByRole("button", { name: "Add", exact: true })).toBeDisabled();
  await limit.press("ArrowUp");
  await expect(limit).toHaveValue("1");
  // Cents can still be typed.
  await limit.fill("2.5");
  expect(await limit.evaluate((e: HTMLInputElement) => e.checkValidity())).toBe(true);
  await limit.fill("10");
  await page.getByLabel(`What is ${name}?`).selectOption("loose");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  const job = page.getByRole("listitem", { name });
  await expect(job.getByText("Done: 2 tunes")).toBeVisible({ timeout: 30_000 });
  expect(await sideways()).toBe(0);
  const back = page.getByRole("button", { name: "Back to results" });
  if (await back.isVisible()) await back.click();
  await page.getByRole("searchbox").fill("Fresh Tune");
  await expect(page.locator(".row").filter({ hasText: "Fresh Tune 1" }).first()).toBeVisible();
});
