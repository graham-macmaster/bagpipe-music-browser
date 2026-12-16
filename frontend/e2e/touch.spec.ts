import { devices, expect, type Page, test } from "@playwright/test";

// Real touch gestures can only be driven in Chromium.
const { viewport, userAgent, deviceScaleFactor, isMobile, hasTouch } = devices["Pixel 7"];
test.skip(({ browserName }) => browserName !== "chromium", "needs Chromium touch input");
test.use({ viewport, userAgent, deviceScaleFactor, isMobile, hasTouch });

const scale = (page: Page) => page.evaluate(() => window.visualViewport!.scale);

/** A finger moving left across the middle of what is on screen. */
async function swipeLeft(page: Page) {
  const cdp = await page.context().newCDPSession(page);
  // Gestures are placed within what a zoomed screen shows.
  const { width, height } = await page.evaluate(() => ({
    width: window.visualViewport!.width,
    height: window.visualViewport!.height,
  }));
  // Explicit touch events: the synthesized scroll gesture does not pan on Linux headless Chromium.
  const y = height * 0.4;
  const from = width * 0.7;
  const steps = 12;
  const at = (x: number) => [{ x, y, id: 1 }];
  await cdp.send("Input.dispatchTouchEvent", {
    type: "touchStart",
    touchPoints: at(from),
  });
  for (let i = 1; i <= steps; i++) {
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: at(from - (width * 0.4 * i) / steps),
    });
    await page.waitForTimeout(16);
  }
  await cdp.send("Input.dispatchTouchEvent", {
    type: "touchEnd",
    touchPoints: [],
  });
}

/**
 * Zoom in as a pinch would. A synthesized pinch gesture is not honored reliably by headless
 * Chromium on CI runners, so the page scale is set directly; panning is still a real touch.
 */
async function pinchIn(page: Page) {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setPageScaleFactor", { pageScaleFactor: 2.5 });
  await expect.poll(() => scale(page)).toBeGreaterThan(1.5);
  // Let the compositor commit the new scale before any finger lands.
  await page.evaluate(
    () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))),
  );
}

/** Swipe left until the zoomed page has panned: a slow CI compositor can drop the first swipe. */
async function panLeft(page: Page, before: number) {
  await expect
    .poll(
      async () => {
        await swipeLeft(page);
        return panned(page);
      },
      { timeout: 15_000, intervals: [250] },
    )
    .toBeGreaterThan(before + 20);
}

const panned = (page: Page) => page.evaluate(() => window.visualViewport!.offsetLeft);

async function openBook(page: Page) {
  await page.goto("/?view=books");
  await page
    .getByRole("main")
    .getByRole("button", { name: /Example Collection/ })
    .click();
  await expect(page.getByRole("img", { name: "Page 1 of Example Collection" })).toBeVisible();
}

test("a finger turns the page, but pans it once zoomed in", async ({ page }) => {
  await openBook(page);
  await swipeLeft(page);
  const second = page.getByRole("img", {
    name: "Page 2 of Example Collection",
  });
  await expect(second).toBeVisible();

  await pinchIn(page);
  const before = await panned(page);
  await panLeft(page, before);
  await expect(second).toBeVisible();
});

test("the music stand pans, and does not turn, once zoomed in", async ({ page }) => {
  await openBook(page);
  await page.getByRole("spinbutton", { name: "Page" }).fill("4");
  await page.keyboard.press("Enter");
  await page.getByRole("main").getByRole("button", { name: "The Long March" }).click();
  await page.getByRole("button", { name: "Full screen" }).click();
  await expect(page.getByTestId("counter")).toHaveText("page 1 of 2");

  await pinchIn(page);
  const before = await panned(page);
  await panLeft(page, before);
  await expect(page.getByTestId("counter")).toHaveText("page 1 of 2");
});

test("a zoomed tune can be panned", async ({ page }) => {
  await openBook(page);
  await page.getByRole("spinbutton", { name: "Page" }).fill("4");
  await page.keyboard.press("Enter");
  await page.getByRole("main").getByRole("button", { name: "The Long March" }).click();
  await expect(page.getByRole("heading", { name: "The Long March" })).toBeVisible();

  await pinchIn(page);
  const before = await panned(page);
  await panLeft(page, before);
});
