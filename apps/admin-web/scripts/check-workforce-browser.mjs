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
  await page.locator("#start").fill(process.env.WORKFORCE_START);
  await page.locator("#end").fill(process.env.WORKFORCE_END);
  await page.locator("#available").selectOption("false");
  await page.getByRole("button", { name: "Add interval", exact: true }).click();
  await page.getByText("Availability updated. Existing assignments were not changed.").waitFor();
  await page.locator('[data-availability="unavailable"]').waitFor();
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
  const night = page.locator(`[data-visit-id="${process.env.WORKFORCE_NIGHT}"]`);
  const carry = page.locator(`[data-visit-id="${process.env.WORKFORCE_CARRY}"]`);
  const simultaneous = page.locator(`[data-visit-id="${process.env.WORKFORCE_SIMULTANEOUS}"]`);
  assert.equal(await night.count(), 2, "Overnight visit must span two days");
  assert.equal(await carry.count(), 1, "Carry-in from prior day must remain visible");
  assert.equal(await simultaneous.count(), 2, "Concurrent overnight visit must span two days");
  const marks = await night.evaluateAll((elements) => elements.map((el) => ({
    left: parseFloat(el.style.left),
    width: parseFloat(el.style.width),
    top: parseFloat(el.style.top),
    date: el.closest("[data-date]").dataset.date,
  })));
  assert.ok(Math.abs(marks[0].left - 23 / 24 * 100) < .01);
  assert.ok(Math.abs(marks[0].width - 1 / 24 * 100) < .01);
  assert.equal(marks[1].left, 0);
  assert.ok(Math.abs(marks[1].width - 3 / 24 * 100) < .01);
  assert.notEqual(marks[0].top, await simultaneous.first().evaluate(el => parseFloat(el.style.top)));
  const fillAction = page.locator(".gap-list__item .button").first();
  const fillBounds = await fillAction.boundingBox();
  assert.ok(fillBounds && fillBounds.x >= 0 && fillBounds.x + fillBounds.width <= 391, "Fill shift action must fit on mobile");
  await page.screenshot({ path: output + "/timeline-mobile.png", fullPage: true });
  await page.setViewportSize({ width: 1440, height: 960 });
  await fit();
  await page.locator(".schedule-details summary").click();
  assert.equal(await page.locator(".schedule-details__item").count(), 4);
  await page.locator(".schedule-details summary").click();
  await night.first().focus();
  await page.getByRole("tooltip").waitFor();
  await page.keyboard.press("Escape");
  await page.getByRole("tooltip").waitFor({ state: "hidden" });
  await page.screenshot({ path: output + "/timeline-desktop.png", fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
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

  await page.goto(base + "/availability?caregiver=" + caregiver);
  await heading("Availability");
  await page.locator("#weekly-pattern-panel > summary").click();
  const series = page.locator('form').filter({ has: page.locator("#series-first") });
  const save = series.getByRole("button", { name: "Save weekly intervals" });
  assert.ok(await save.isDisabled());
  await series.locator("#series-first").fill(process.env.WORKFORCE_SERIES_FIRST);
  await series.locator("#series-last").fill(process.env.WORKFORCE_SERIES_LAST);
  await series.locator(`input[name="weekday"][value="${process.env.WORKFORCE_SERIES_WEEKDAY}"]`).check();
  await series.locator("#series-start").fill("22:00");
  await series.locator("#series-end").fill("02:00");
  await series.getByText("Intervals to add: 2", { exact: true }).waitFor();
  assert.ok(await save.isEnabled());
  await fit();
  await page.screenshot({ path: output + "/weekly-pattern-mobile.png", fullPage: true });
  await page.setViewportSize({ width: 1440, height: 960 });
  await fit();
  await page.screenshot({ path: output + "/weekly-pattern-desktop.png", fullPage: true });
  await save.click();
  await page.getByText("Availability updated. Existing assignments were not changed.").waitFor();
  assert.equal(await page.locator('[data-availability="available"]').count(), 2);
  assert.equal(await page.locator('[data-availability="unavailable"]').count(), 1);
  // Repeating the same pattern must not overwrite or duplicate existing windows.
  await page.locator("#weekly-pattern-panel > summary").click();
  await series.locator("#series-first").fill(process.env.WORKFORCE_SERIES_FIRST);
  await series.locator("#series-last").fill(process.env.WORKFORCE_SERIES_LAST);
  await series.locator(`input[name="weekday"][value="${process.env.WORKFORCE_SERIES_WEEKDAY}"]`).check();
  await series.locator("#series-start").fill("22:00");
  await series.locator("#series-end").fill("02:00");
  await series.getByText(/This pattern overlaps recorded availability/).waitFor();
  assert.ok(await save.isDisabled());
  await page.screenshot({ path: output + "/weekly-pattern-conflict.png", fullPage: true });
  await page.locator("#weekly-pattern-panel > summary").click();
  await page.locator("#leave-panel > summary").click();
  const leave = page.locator("form").filter({ has: page.locator("#leave-start") });
  const saveLeave = leave.getByRole("button", { name: "Record absence" });
  const absenceStart = process.env.WORKFORCE_SERIES_FIRST + "T23:00";
  const nextDay = new Date(process.env.WORKFORCE_SERIES_FIRST + "T00:00Z");
  nextDay.setUTCDate(nextDay.getUTCDate() + 1);
  const absenceEnd = nextDay.toISOString().slice(0, 10) + "T00:00";
  const staleSnapshot = await leave.locator('input[name="expected"]').inputValue();
  await leave.locator("#leave-start").fill(absenceStart);
  await leave.locator("#leave-end").fill(absenceEnd);
  await leave.getByText("1 existing intervals affected; 5 intervals after saving.", { exact: true }).waitFor();
  assert.ok(await saveLeave.isDisabled());
  await leave.getByRole("checkbox").check();
  await saveLeave.click();
  await page.getByText("Availability updated. Existing assignments were not changed.").waitFor();
  assert.equal(await page.locator('[data-availability="available"]').count(), 3);
  assert.equal(await page.locator('[data-availability="unavailable"]').count(), 2);
  const stale = await context.request.post(base + "/api/availability", {
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    data: new URLSearchParams({ caregiver, expected: staleSnapshot, operation: "leave", start: absenceStart, end: absenceEnd, confirmed: "yes" }).toString(),
    maxRedirects: 0,
  });
  assert.equal(stale.status(), 303);
  assert.match(stale.headers().location, /error=1/);
  await page.reload();
  assert.equal(await page.locator('[data-availability="available"]').count(), 3);
  assert.equal(await page.locator('[data-availability="unavailable"]').count(), 2);
  await fit();
  await page.screenshot({ path: output + "/absence-override-desktop.png", fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });

  await context.addCookies([{ name: "careos_locale", value: "es", url: base }]);
  await page.goto(base + "/availability?caregiver=" + caregiver);
  await heading("Disponibilidad");
  assert.equal(await page.locator("html").getAttribute("lang"), "es");
  await fit();
  const removeAction = page.locator(".availability-record form .button").first();
  const removeBounds = await removeAction.boundingBox();
  assert.ok(removeBounds && removeBounds.x >= 0 && removeBounds.x + removeBounds.width <= 391, "Remove interval action must fit on mobile");
  await page.screenshot({ path: output + "/availability-spanish-mobile.png", fullPage: true });
  assert.deepEqual(errors, []);
  console.log("Workforce browser checks passed; twenty screenshots captured.");
} catch (error) {
  console.error("Browser failed at", new URL(page.url()).pathname);
  await page.screenshot({ path: output + "/failure.png", fullPage: true });
  throw error;
} finally {
  await browser.close();
}
