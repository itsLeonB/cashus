import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./browser",
  testMatch: "**/*.pw.ts",
  fullyParallel: false,
  workers: 1,
  forbidOnly: true,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [["list"], ["html", { outputFolder: "playwright-report", open: "never" }]],
  outputDir: "test-results",
  use: {
    // Keep classic scrollbars: the retained 429px card check includes their 15px width.
    browserName: "chromium", launchOptions: { ignoreDefaultArgs: ["--hide-scrollbars"] }, viewport: { width: 1024, height: 900 },
    locale: "en-US", timezoneId: "Asia/Tokyo", serviceWorkers: "block",
    trace: "retain-on-failure", screenshot: "only-on-failure",
  },
});
