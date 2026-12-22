import { expect, test } from "@playwright/test";

test("overview shows the voyage strip and a day opens", async ({ page }) => {
  await page.goto("/");
  const strip = page.getByRole("application", { name: /Voyage strip/ });
  await expect(strip).toBeVisible();
  await strip.focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("Enter");
  await expect(page.getByText(/Ask about this day/i).first()).toBeVisible();
});

test("reports table lists rows and offers exports", async ({ page }) => {
  await page.goto("/reports");
  await expect(page.getByRole("heading", { name: "Reports" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Findings CSV/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /SVD XML/ })).toBeVisible();
  await expect(page.locator("tbody tr").first()).toBeVisible();
});

test("assistant streams an answer with Show working", async ({ page }) => {
  await page.goto("/assistant");
  await page.getByPlaceholder(/Ask about voyages/).fill("Summarise voyage V01");
  await page.getByRole("button", { name: "Send question" }).click();
  await expect(page.getByText("in the tool results.")).toBeVisible();
  await expect(page.getByRole("button", { name: /Show working/ }).first()).toBeVisible();
});

test("evals and data pages load", async ({ page }) => {
  await page.goto("/evals");
  await expect(page.getByRole("heading", { name: "Evals" })).toBeVisible();
  await page.goto("/data");
  await expect(page.getByRole("button", { name: /Choose CSV/ })).toBeVisible();
});
