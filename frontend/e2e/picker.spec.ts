import { spawn } from "node:child_process";
import { createInterface } from "node:readline";

import { expect, test } from "@playwright/test";

// The page `bagpipe drive check --picker` serves, with Google's script stood in for.
const google = (picked: string) => `
  window.gapi = { load: (name, ready) => ready() };
  class Builder {
    addView() { return this; }
    setOAuthToken() { return this; }
    setDeveloperKey() { return this; }
    setAppId() { return this; }
    setOrigin() { return this; }
    setCallback(callback) { this.callback = callback; return this; }
    build() {
      return {
        setVisible: () => {
          const button = document.createElement("button");
          button.textContent = "mine.pdf";
          button.onclick = () =>
            this.callback({ action: "picked", docs: [{ id: ${JSON.stringify(picked)} }] });
          document.body.append(button);
        },
      };
    }
  }
  window.google = {
    picker: { PickerBuilder: Builder, DocsView: class { setMimeTypes() { return this; } } },
  };
`;

test("the picker check opens Google's picker and reads what is picked", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "the check is run on the computer");
  const server = spawn("uv", ["run", "python", "-m", "tests.picker_server"], {
    cwd: "../backend",
  });
  try {
    const lines = createInterface({ input: server.stdout })[Symbol.asyncIterator]();
    const line = async () => String((await lines.next()).value);
    const picked = await line();
    const address = await line();
    await page.route("https://apis.google.com/js/api.js", (route) =>
      route.fulfill({ contentType: "text/javascript", body: google(picked) }),
    );
    await page.goto(address);
    await page.getByRole("button", { name: "mine.pdf" }).click();
    await expect(page.getByText("Picked. Return to the terminal.")).toBeVisible();
    expect(await line()).toContain('PASS: read the picked file "mine.pdf"');
  } finally {
    server.kill();
  }
});
