import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e", timeout: 90_000, retries: 0, workers: 1,
  use: { baseURL: process.env.E2E_BASE_URL ?? "http://localhost:5173", screenshot: "only-on-failure", trace: "retain-on-failure" },
  webServer: process.env.E2E_BASE_URL ? undefined : { command: "npm run dev", url: "http://localhost:5173", reuseExistingServer: true, timeout: 60_000 },
});
