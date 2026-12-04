import { defineConfig, devices } from "@playwright/test";

export const OPEN = "http://127.0.0.1:8765";
export const LOCKED = "http://127.0.0.1:8766";
export const DRIVE = "http://127.0.0.1:8767";

const server = (port: number, extra = "") => ({
  command: `uv run python -m tests.ui_server --port ${port} ${extra}`,
  cwd: "../backend",
  url: `http://127.0.0.1:${port}/api/session`,
  reuseExistingServer: false,
  timeout: 60_000,
});

export default defineConfig({
  testDir: "e2e",
  workers: 1,
  forbidOnly: !!process.env.CI,
  use: { baseURL: OPEN, trace: "retain-on-failure" },
  projects: [
    {
      name: "desktop",
      use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } },
    },
    { name: "tablet", use: { ...devices["iPad (gen 7)"] } },
    { name: "phone", use: { ...devices["iPhone 14"] } },
  ],
  webServer: [server(8765), server(8766, '--passcode "open sesame"'), server(8767, "--drive")],
});
