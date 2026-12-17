import { expect, test, Page } from "@playwright/test";
import path from "node:path";

// Requires the stack running with seeded demo data:  docker compose up -d && make seed
const PW = process.env.SEED_DEMO_PASSWORD ?? "DemoPass#2026";
const FIX = path.resolve(process.cwd(), "../fixtures");

async function login(page: Page, key: string) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(`${key}@demo.example.com`);
  await page.getByLabel("Password").fill(PW);
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.getByTestId("context-panel")).toBeVisible();
}

test("owner sees dashboard, firm and role context", async ({ page }) => {
  await login(page, "owner.a");
  await expect(page.getByTestId("context-panel")).toContainText("Aster");
  await expect(page.getByTestId("context-panel")).toContainText("owner");
  await expect(page.getByTestId("stat-Documents")).not.toHaveText("0");
});

test("accountant only sees assigned client", async ({ page }) => {
  await login(page, "alice");
  const options = await page.locator("#client-switch option").allTextContents();
  expect(options.join("|")).toContain("Juniper");
  expect(options.join("|")).not.toContain("Meridian");
  expect(options.join("|")).not.toContain("Cedar");
});

test("document inspector shows provenance highlight", async ({ page }) => {
  await login(page, "owner.a");
  await page.goto("/clients");
  await page.getByRole("link", { name: "Documents" }).first().click();
  await page.locator("table a").first().click();
  await page.getByText(/Fields \(/).click();
  await page.locator("tbody tr").first().click();
  await expect(page.getByTestId("bbox-highlight").first()).toBeVisible({ timeout: 20_000 });
});

test("chat returns cited evidence and cache HIT on repeat", async ({ page }) => {
  await login(page, "owner.a");
  await page.goto("/clients");
  await page.getByRole("link", { name: "Ask AI" }).first().click();
  await page.getByLabel("Mode").selectOption("search");
  const ask = async () => { await page.getByLabel("Question").fill("payment terms"); await page.getByRole("button", { name: "Search" }).click(); };
  await ask();
  await expect(page.getByTestId("evidence-card").first()).toBeVisible({ timeout: 30_000 });
  await ask();
  await expect(page.getByTestId("cache-indicator").last()).toContainText("HIT", { timeout: 30_000 });
});

test("duplicate upload is reported, not silently stored", async ({ page }) => {
  await login(page, "owner.a");
  await page.goto("/clients");
  await page.locator("div", { hasText: "Juniper Transit" }).getByRole("link", { name: "Documents" }).first().click();
  const dir = path.join(FIX, "01_Juniper_Transit");
  const f = (await import("node:fs")).readdirSync(dir).find((x) => /\.(pdf|png|jpe?g)$/i.test(x))!;
  await page.getByTestId("file-input").setInputFiles(path.join(dir, f));
  // seeded workspace already contains this exact content => must be flagged duplicate
  await expect(page.getByTestId("upload-results")).toContainText("duplicate", { timeout: 30_000 });
});
