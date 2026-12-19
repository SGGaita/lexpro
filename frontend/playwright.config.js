// End-to-end smoke tests. Expects the API on API_PROXY_URL (default http://127.0.0.1:8000)
// with the e2e seed loaded: `cd backend && python -m app.scripts.e2e_seed`.
const { defineConfig, devices } = require("@playwright/test");

const PORT = process.env.E2E_PORT || 3100;

module.exports = defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    // Use an installed Chrome when PLAYWRIGHT_CHANNEL=chrome (no browser download needed).
    ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}),
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
  ],
  webServer: {
    command: `npx next start -p ${PORT} -H 127.0.0.1`,
    url: `http://127.0.0.1:${PORT}/login`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    env: { API_PROXY_URL: process.env.API_PROXY_URL || "http://127.0.0.1:8000" },
  },
});
