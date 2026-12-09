import assert from "node:assert/strict";
import { chromium } from "playwright";

const base = "http://127.0.0.1:3100";
const output = "workforce-browser-artifacts";
const browser = await chromium.launch({ headless: true });
const requester = await browser.newContext({ viewport: { width: 1440, height: 960 }, locale: "en-US" });
const reviewer = await browser.newContext({ viewport: { width: 1440, height: 960 }, locale: "en-US" });
for (const [context, token] of [[requester, process.env.WORKFORCE_BROWSER_SESSION], [reviewer, process.env.CORRECTION_REVIEWER_SESSION]]) {
  await context.addCookies([
    { name: "careos_access", value: token, url: base, httpOnly: true },
    { name: "careos_locale", value: "en", url: base },
  ]);
}
const page = await requester.newPage();
const independent = await reviewer.newPage();
const errors = [];
for (const screen of [page, independent]) screen.on("pageerror", e => errors.push(e.message));
const screenshot = (screen, suffix) => screen.screenshot({ path: `${output}/correction-review-${suffix}.png`, fullPage: true });
try {
  await page.goto(base + "/exceptions/offline/" + process.env.CORRECTION_SOURCE);
  await page.getByText("Request separate correction review", { exact: true }).first().click();
  const start = new Date(Date.now() - 3600000);
  const end = new Date(Date.now() - 1800000);
  await page.getByLabel("Proposed clock-in (UTC)").fill(start.toISOString());
  await page.getByLabel("Proposed clock-out (UTC)").fill(end.toISOString());
  await page.getByLabel("Reason and supporting reference (required)").fill("Synthetic time discrepancy; original report reviewed.");
  await page.getByLabel("I understand this is a review-only proposal or decision, not an EVV correction.").check();
  await screenshot(page, "request");
  await page.getByRole("button", { name: "Request separate correction review" }).click();
  await page.waitForURL(/\/exceptions\/correction\/[a-f0-9-]{36}$/);
  const caseUrl = page.url();
  await page.getByText("A different authorized staff member must decide this proposal.").waitFor();
  assert.equal(await page.getByRole("button", { name: "Record independent decision" }).count(), 0);
  await screenshot(page, "self-review-blocked");
  await independent.goto(caseUrl);
  await independent.getByRole("heading", { name: "Independent EVV correction review" }).waitFor();
  await independent.getByText("No accepted EVV record", { exact: true }).waitFor();
  await screenshot(independent, "review-desktop");
  await independent.setViewportSize({ width: 390, height: 844 });
  await screenshot(independent, "review-mobile");
  await independent.getByLabel("Independent decision", { exact: true }).selectOption("endorsed_for_external_review");
  await independent.getByLabel("Decision rationale (required)").fill("Separate external review only; no EVV accepted.");
  await independent.getByLabel("I understand this is a review-only proposal or decision, not an EVV correction.").check();
  await independent.getByRole("button", { name: "Record independent decision" }).click();
  await independent.getByText("Separate external review only; no EVV accepted.", { exact: true }).waitFor();
  assert.equal(await independent.getByRole("button", { name: "Record independent decision" }).count(), 0);
  await screenshot(independent, "decision");
  await page.goto(base + "/exceptions/offline/" + process.env.CORRECTION_SOURCE);
  await page.getByRole("link", { name: "Open correction review" }).click();
  await page.waitForURL(caseUrl);
  await page.getByText("Separate external review only; no EVV accepted.", { exact: true }).waitFor();
  assert.deepEqual(errors, []);
  console.log("Independent correction review browser journey passed.");
} catch (error) {
  await screenshot(page, "requester-failure");
  await screenshot(independent, "reviewer-failure");
  throw error;
} finally {
  await browser.close();
}
