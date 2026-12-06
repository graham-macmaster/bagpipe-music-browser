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
  await cdp.send("Input.synthesizeScrollGesture", {
    x: width * 0.6,
    y: height * 0.4,
    xDistance: -width * 0.4,
    gestureSourceType: "touch",
  });
}

async function pinchIn(page: Page) {
  const cdp = await page.context().newCDPSession(page);
  const { width, height } = page.viewportSize()!;
  await cdp.send("Input.synthesizePinchGesture", {
    x: width / 2,
    y: height * 0.4,
    scaleFactor: 2.5,
    gestureSourceType: "touch",
  });
  await expect.poll(() => scale(page)).toBeGreaterThan(1.5);
}

const panned = (page: Page) => page.evaluate(() => window.visualViewport!.offsetLeft);

async function openBook(page: Page) {
  await page.goto("/?view=books");
  await page.getByRole("main").getByRole("button", { name: /Example Collection/ }).click();
  await expect(page.getByRole("img", { name: "Page 1 of Example Collection" })).toBeVisible();
}

test("a finger turns the page, but pans it once zoomed in", async ({ page }) => {
  await openBook(page);
  await swipeLeft(page);
  const second = page.getByRole("img", { name: "Page 2 of Example Collection" });
  await expect(second).toBeVisible();

  await pinchIn(page);
  const before = await panned(page);
  await swipeLeft(page);
  await expect.poll(() => panned(page)).toBeGreaterThan(before + 20);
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
  await swipeLeft(page);
  await expect.poll(() => panned(page)).toBeGreaterThan(before + 20);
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
  await swipeLeft(page);
  await expect.poll(() => panned(page)).toBeGreaterThan(before + 20);
});
