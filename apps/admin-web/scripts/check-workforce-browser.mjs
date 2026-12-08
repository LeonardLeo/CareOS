import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { chromium } from "playwright";

const base = "http://127.0.0.1:3100";
const output = "workforce-browser-artifacts";
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 960 }, locale: "en-US" });
await context.addCookies([
  { name: "careos_access", value: process.env.WORKFORCE_BROWSER_SESSION, url: base, httpOnly: true },
  { name: "careos_locale", value: "en", url: base },
]);
const page = await context.newPage();
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const visit = process.env.WORKFORCE_VISIT;
const caregiver = process.env.WORKFORCE_CAREGIVER;

async function heading(name) {
  await page.getByRole("heading", { name, exact: true }).waitFor();
}

async function fit() {
  const widths = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    page: document.documentElement.scrollWidth,
  }));
  assert.ok(widths.page <= widths.viewport + 1, JSON.stringify(widths));
}

try {
  await page.goto(base + "/availability?caregiver=" + caregiver);
  await heading("Availability");
  await page.getByText("No availability recorded", { exact: true }).waitFor();
  await page.getByLabel("Start (UTC)", { exact: true }).fill(process.env.WORKFORCE_START);
  await page.getByLabel("End (UTC)", { exact: true }).fill(process.env.WORKFORCE_END);
  await page.locator("#available").selectOption("false");
  await page.getByRole("button", { name: "Add interval", exact: true }).click();
  await page.getByText("Availability updated. Existing assignments were not changed.").waitFor();
  await page.getByRole("cell", { name: "Unavailable", exact: true }).waitFor();
  await fit();
  await page.screenshot({ path: output + "/availability-desktop.png", fullPage: true });

  await page.goto(base + "/assignment-risks");
  await heading("Assignment risks");
  const risk = page.getByRole("row").filter({ hasText: "Morgan Reed" });
  await risk.getByText(/unavailable/i).waitFor();
  await fit();
  await page.screenshot({ path: output + "/assignment-risks-desktop.png", fullPage: true });
  await risk.getByRole("link", { name: "Review replacement" }).click();
  await heading("Replace caregiver");
  await page.getByText("Avery Chen", { exact: true }).waitFor();
  assert.equal(await page.getByRole("button", { name: "Replace with Morgan Reed" }).count(), 0);
  await fit();
  await page.screenshot({ path: output + "/replacement-desktop.png", fullPage: true });

  await page.setViewportSize({ width: 390, height: 844 });
  await fit();
  await page.screenshot({ path: output + "/replacement-mobile.png", fullPage: true });
  await page.getByLabel("Reason for replacement").fill("Synthetic cover confirmed");
  await page.getByLabel("I have confirmed availability, travel and the care handover.").check();
  await page.getByRole("button", { name: "Replace with Avery Chen" }).click();
  await page.getByText("Replacement saved. Confirm the updated handover with the care team.").waitFor();
  await page.getByText("Avery Chen", { exact: true }).waitFor();
  await page.screenshot({ path: output + "/replacement-confirmed-mobile.png", fullPage: true });

  await page.goto(base + "/assignment-risks");
  await heading("Assignment risks");
  await page.getByText("No assignment failures found on this page").waitFor();
  await fit();
  await page.screenshot({ path: output + "/risk-cleared-mobile.png", fullPage: true });

  await context.addCookies([{ name: "careos_locale", value: "es", url: base }]);
  await page.goto(base + "/availability?caregiver=" + caregiver);
  await heading("Disponibilidad");
  assert.equal(await page.locator("html").getAttribute("lang"), "es");
  await fit();
  await page.screenshot({ path: output + "/availability-spanish-mobile.png", fullPage: true });
  assert.deepEqual(errors, []);
  console.log("Workforce browser checks passed; seven screenshots captured.");
} catch (error) {
  console.error("Browser failed at", new URL(page.url()).pathname);
  await page.screenshot({ path: output + "/failure.png", fullPage: true });
  throw error;
} finally {
  await browser.close();
}
