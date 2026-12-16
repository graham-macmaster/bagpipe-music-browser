import { expect, type Page, test } from "@playwright/test";

const problems: string[] = [];

test.beforeEach(({ page }) => {
  problems.length = 0;
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") problems.push(message.text());
  });
});
test.afterEach(() => expect(problems).toEqual([]));

const row = (page: Page, title: string) =>
  page.locator(".row").filter({ hasText: title }).first();

async function noSidewaysScroll(page: Page) {
  const over = await page.evaluate(() =>
    [...document.querySelectorAll("html, .list, .pane")]
      .filter((e) => e.scrollWidth > e.clientWidth + 1)
      .map((e) => e.className || e.tagName),
  );
  expect(over).toEqual([]);
}

/** The sheet is drawn, and really shows ink (not blank or cropped away). */
async function sheetShows(page: Page, nth = 0) {
  const image = page.getByRole("img", { name: /Sheet music/ }).nth(nth);
  await expect
    .poll(() => image.evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth))
    .toBeGreaterThan(0);
  const box = (await image.locator("..").boundingBox())!;
  expect(box.width).toBeGreaterThan(200);
  expect(box.height).toBeGreaterThan(50);
}

test("search, open a tune, see the crop and the whole page", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("searchbox").fill("sampel march");
  await row(page, "A Sample March").click();
  await expect(page.getByRole("heading", { name: "A Sample March" })).toBeVisible();
  await sheetShows(page, 0);
  await sheetShows(page, 1);
  const crop = (await page.locator(".sheet.crop").first().boundingBox())!;
  const image = (await page.locator(".sheet.crop img").first().boundingBox())!;
  expect(image.width).toBeGreaterThan(crop.width);
  expect(image.x).toBeLessThan(crop.x);
  await noSidewaysScroll(page);
  await page.getByRole("button", { name: "Whole page" }).click();
  await expect(page.getByTestId("outline").first()).toBeVisible();
  await noSidewaysScroll(page);
  const pdf = await page.request.get(
    (await page.getByRole("link", { name: "Open PDF" }).getAttribute("href"))!,
  );
  expect(pdf.headers()["content-type"]).toBe("application/pdf");
});

test("rotate a sideways scan and find it kept", async ({ page }) => {
  const shape = () =>
    page
      .getByRole("img", { name: /Sheet music/ })
      .first()
      .evaluate((i: HTMLImageElement) => i.complete && [i.naturalWidth, i.naturalHeight]);
  await page.goto("/");
  await page.getByRole("searchbox").fill("sampel march");
  await row(page, "A Sample March").click();
  await expect(page.getByRole("heading", { name: "A Sample March" })).toBeVisible();
  await sheetShows(page);
  await expect.poll(shape).toBeTruthy();
  const [width, height] = (await shape()) as number[];
  const turn = async () => {
    const before = (await page.getByRole("img", { name: /Sheet music/ }).first().getAttribute("src"))!;
    await page.getByRole("button", { name: "Rotate page 1" }).click();
    await expect(page.getByRole("img", { name: /Sheet music/ }).first()).not.toHaveAttribute(
      "src",
      before,
    );
  };
  try {
    await turn();
    await expect.poll(shape).toEqual([height, width]);
    await sheetShows(page);
    await noSidewaysScroll(page);
    await page.reload();
    await expect.poll(shape).toEqual([height, width]);
  } finally {
    // The library is shared with the other tests: finish the full turn.
    for (let i = 0; i < 3; i++) await turn();
  }
  await expect.poll(shape).toEqual([width, height]);
});

test("filters and switching sources", async ({ page, isMobile }) => {
  await page.goto("/");
  const toggle = page.getByRole("button", { name: /^Filters/ });
  await toggle.click();
  await page.getByLabel("Type").selectOption("reel");
  await expect(page.locator(".row")).toHaveCount(1);
  await expect(row(page, "Sample Reel")).toContainText("in 3 sources");
  await noSidewaysScroll(page);
  await toggle.click();
  await row(page, "Sample Reel").click();
  await expect(page.getByTestId("facts")).toContainText("Loose sheet");
  await page.getByRole("button", { name: "Example Collection, p. 7 (printed 17)" }).click();
  await expect(page.locator(".source")).toContainText("Example Collection, p. 7");
  await sheetShows(page);
  if (isMobile) await noSidewaysScroll(page);
});

test("edit parts, and it is still there after reloading", async ({ page }, info) => {
  const title = `Exercise 0${["desktop", "tablet", "phone"].indexOf(info.project.name) + 1}`;
  await page.goto("/");
  await row(page, title).click();
  await page.getByRole("button", { name: "Edit details" }).click();
  const form = page.getByRole("form", { name: "Edit details" });
  await form.getByLabel("Parts").fill("4");
  await form.getByLabel("I have checked this tune").check();
  await noSidewaysScroll(page);
  await form.getByRole("button", { name: "Save" }).click();
  await expect(page.getByTestId("facts")).toContainText("4 parts");
  await page.reload();
  await expect(page.getByTestId("facts")).toContainText("4 parts");
  await expect(page.getByTestId("facts")).not.toContainText("unreviewed");
});

test("music stand turns pages and fits each on the screen", async ({ page, isMobile }) => {
  await page.goto("/");
  await row(page, "A Sample March").click();
  await page.getByRole("button", { name: "Full screen" }).click();
  const stand = page.getByRole("dialog", { name: "Music stand" });
  const counter = page.getByTestId("counter");
  const fits = async () => {
    const sheet = (await stand.locator(".sheet").boundingBox())!;
    const screen = page.viewportSize()!;
    expect(sheet.x).toBeGreaterThanOrEqual(-1);
    expect(sheet.y).toBeGreaterThanOrEqual(-1);
    expect(sheet.x + sheet.width).toBeLessThanOrEqual(screen.width + 1);
    expect(sheet.y + sheet.height).toBeLessThanOrEqual(screen.height + 1);
    // As large as it can be: touching the sides or the top and bottom.
    expect(
      Math.max(sheet.width / screen.width, sheet.height / screen.height),
    ).toBeGreaterThan(0.95);
  };
  await expect(counter).toHaveText("page 1 of 2");
  await fits();
  await page.keyboard.press("PageDown");
  await expect(counter).toHaveText("page 2 of 2");
  const { width, height } = page.viewportSize()!;
  await page.mouse.click(width * 0.1, height / 2);
  await expect(counter).toHaveText("page 1 of 2");
  await page.mouse.click(width * 0.9, height / 2);
  await expect(counter).toHaveText("page 2 of 2");
  if (isMobile) {
    await page.setViewportSize({ width: height, height: width }); // turned on its side
    await fits();
  }
  await page.goBack();
  await expect(stand).toBeHidden();
  await expect(page.getByRole("heading", { name: "A Sample March" })).toBeVisible();
});

test("going back keeps the place in the list", async ({ page, viewport }) => {
  test.skip(viewport!.width >= 760, "the list stays on screen");
  await page.goto("/");
  const list = page.locator(".list");
  await row(page, "Exercise 15").scrollIntoViewIfNeeded();
  const before = await list.evaluate((e) => e.scrollTop);
  expect(before).toBeGreaterThan(100);
  await row(page, "Exercise 15").click();
  await expect(page.getByRole("heading", { name: "Exercise 15" })).toBeVisible();
  await page.getByRole("button", { name: "Back to results" }).click();
  await expect(row(page, "Exercise 15")).toBeVisible();
  expect(await list.evaluate((e) => e.scrollTop)).toBe(before);
});

test("sheet music stays black on white in a dark room", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/?tune=1");
  await sheetShows(page);
  const colour = (selector: string) =>
    page.locator(selector).first().evaluate((e) => getComputedStyle(e).backgroundColor);
  expect(await colour(".sheet")).toBe("rgb(255, 255, 255)");
  expect(await colour("body")).not.toBe("rgb(255, 255, 255)");
});

test("the back button works after Back to results", async ({ page, viewport }) => {
  test.skip(viewport!.width >= 760, "the list stays on screen");
  await page.goto("about:blank");
  await page.goto("/");
  for (const title of ["Exercise 05", "Exercise 06"]) {
    await row(page, title).click();
    await page.getByRole("button", { name: "Back to results" }).click();
    await expect(row(page, title)).toBeVisible();
  }
  await page.goBack(); // one press leaves the app; no copies of the list pile up
  await expect(page).toHaveURL("about:blank");
});

test("Space turns pages on the music stand", async ({ page }) => {
  await page.goto("/");
  await row(page, "A Sample March").click();
  await page.getByRole("button", { name: "Full screen" }).click();
  await expect(page.getByTestId("counter")).toHaveText("page 1 of 2");
  await page.keyboard.press("Space");
  await expect(page.getByTestId("counter")).toHaveText("page 2 of 2");
});

test("nothing hides behind a notch with the phone on its side", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "only Chromium can pretend to have a notch");
  const side = 59; // iPhone Dynamic Island, landscape
  const session = await page.context().newCDPSession(page);
  await session.send("Emulation.setSafeAreaInsetsOverride", {
    insets: { left: side, right: side, bottom: 21 },
  });
  // Wide enough for two columns, and narrow enough for one.
  for (const width of [852, 700]) {
    await page.setViewportSize({ width, height: 393 });
    for (const address of ["/", "/?tune=1"]) {
      await page.goto(address);
      await expect(page.locator(address === "/" ? ".row" : ".sheet").first()).toBeVisible();
      const hidden = await page.evaluate(
        (side) =>
          [...document.querySelectorAll("input, button, .button, h1, header p, .row, .sheet")]
            .filter((e) => e.checkVisibility({ visibilityProperty: true }))
            .map((e) => ({ what: e.className || e.tagName, box: e.getBoundingClientRect() }))
            .filter(({ box }) => box.left < side || box.right > innerWidth - side)
            .map(({ what }) => what),
        side,
      );
      expect(hidden, `${address} at ${width}`).toEqual([]);
    }
  }
});
