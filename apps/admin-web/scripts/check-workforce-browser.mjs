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

async function checkException(label, visible) {
  for (let attempt = 0; attempt < 20; attempt++) {
    await page.goto(base + "/exceptions");
    await page.locator("main .stat-grid").waitFor();
    assert.equal(await page.locator("main .error-note").count(), 0, "Exception queue returned an application error");
    const item = page.getByText(label, { exact: true });
    if (await item.isVisible() === visible) {
      if (visible) {
        const card = item.locator("xpath=ancestor::div[contains(concat(' ', normalize-space(@class), ' '), ' suggestion ')][1]");
        assert.equal(await card.getByRole("link", { name: "Review visit" }).getAttribute("href"), "/assignment-risks/" + visit);
      } else {
        // Absence is meaningful only when the actual queue rendered, not on an error page.
        assert.equal(await item.count(), 0, "Cleared alert must be absent from the rendered queue");
      }
      return;
    }
    await page.waitForTimeout(250);
  }
  throw new Error(`Worker exception ${label} did not become ${visible ? "visible" : "cleared"}`);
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
  await checkException("Assignment eligibility changed", true);
  await fit();
  await page.screenshot({ path: output + "/workforce-alert-desktop.png", fullPage: true });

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
  const menu = page.getByRole("button", { name: /Menu.*Assignment risks/ });
  await menu.waitFor();
  assert.equal(await menu.getAttribute("aria-expanded"), "false");
  const mainTop = await page.locator("main").evaluate((element) => element.getBoundingClientRect().top);
  assert.ok(mainTop < 250, "Navigation must not consume the first mobile viewport");
  await menu.click();
  assert.equal(await menu.getAttribute("aria-expanded"), "true");
  await page.getByRole("navigation").getByRole("link", { name: "Availability" }).waitFor();
  await menu.click();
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

  await checkException("Assignment eligibility changed", false);
  await checkException("Confirmation due", true);
  await fit();
  await page.screenshot({ path: output + "/workforce-confirmation-alert-mobile.png", fullPage: true });

  await page.goto(base + "/scheduling");
  await page.getByRole("heading", { name: "Awaiting caregiver confirmation" }).waitFor();
  const pending = page.getByRole("listitem").filter({ hasText: "Avery Chen" });
  await pending.waitFor();
  const reviewLink = pending.getByRole("link", { name: "Review assignment" });
  await reviewLink.waitFor();
  await fit();
  const bounds = await reviewLink.boundingBox();
  assert.ok(bounds && bounds.x >= 0 && bounds.x + bounds.width <= 391, "Confirmation action must fit on mobile");
  await page.screenshot({ path: output + "/pending-confirmation-admin.png", fullPage: true });

  const mobileContext = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: "en-US" });
  await mobileContext.addInitScript((token) => {
    sessionStorage.setItem("careos:access", token);
    localStorage.setItem("careos:locale", "en");
  }, process.env.WORKFORCE_REPLACEMENT_SESSION);
  const mobile = await mobileContext.newPage();
  mobile.on("pageerror", (error) => errors.push(error.message));
  try {
    await mobile.goto("http://127.0.0.1:3001/");
    await mobile.getByRole("heading", { name: "Upcoming assignments" }).waitFor();
    await mobile.getByText("Synthetic Client A", { exact: true }).waitFor();
    const confirm = mobile.getByRole("button", { name: "Confirm assignment", exact: true });
    await confirm.waitFor();
    await mobileContext.setOffline(true);
    await mobile.waitForFunction(() => [...document.querySelectorAll("button")].some((b) => b.textContent.trim() === "Confirm assignment" && b.disabled));
    await mobile.screenshot({ path: output + "/caregiver-confirmation-offline.png", fullPage: true });
    await mobileContext.setOffline(false);
    await confirm.click();
    await mobile.getByText("Assignment confirmed", { exact: true }).waitFor();
    await mobile.screenshot({ path: output + "/caregiver-confirmation-success.png", fullPage: true });
    await page.reload();
    await page.getByText("No upcoming assignments awaiting confirmation", { exact: true }).waitFor();
    await page.screenshot({ path: output + "/confirmation-cleared-admin.png", fullPage: true });
  } catch (error) {
    await mobile.screenshot({ path: output + "/caregiver-failure.png", fullPage: true });
    throw error;
  } finally {
    await mobileContext.close();
  }

  await checkException("Confirmation due", false);
  await fit();
  await page.screenshot({ path: output + "/workforce-alert-cleared-mobile.png", fullPage: true });

  await context.addCookies([{ name: "careos_locale", value: "es", url: base }]);
  await page.goto(base + "/availability?caregiver=" + caregiver);
  await heading("Disponibilidad");
  assert.equal(await page.locator("html").getAttribute("lang"), "es");
  await fit();
  await page.screenshot({ path: output + "/availability-spanish-mobile.png", fullPage: true });
  assert.deepEqual(errors, []);
  console.log("Workforce browser checks passed; fourteen screenshots captured.");
} catch (error) {
  console.error("Browser failed at", new URL(page.url()).pathname);
  await page.screenshot({ path: output + "/failure.png", fullPage: true });
  throw error;
} finally {
  await browser.close();
}
