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
  await independent.locator('form[action="/api/exceptions/correction/decision"]').getByLabel("I understand this is a review-only proposal or decision, not an EVV correction.").check();
  await independent.getByRole("button", { name: "Record independent decision" }).click();
  await independent.getByText("Separate external review only; no EVV accepted.", { exact: true }).waitFor();
  assert.equal(await independent.getByRole("button", { name: "Record independent decision" }).count(), 0);
  await screenshot(independent, "decision");
  await page.goto(base + "/exceptions/offline/" + process.env.CORRECTION_SOURCE);
  await page.getByRole("link", { name: "Open correction review" }).click();
  await page.waitForURL(caseUrl);
  await page.getByText("Separate external review only; no EVV accepted.", { exact: true }).waitFor();
  await page.locator("summary").filter({ hasText: "Create replacement proposal" }).click();
  await page.getByLabel("Reason and supporting reference (required)").fill("New synthetic supporting information.");
  await page.getByLabel("Reason for replacing this proposal (required)").fill("Additional source information.");
  await page.getByLabel("I understand the replacement requires fresh independent review and does not apply a correction.").check();
  await page.getByRole("button", { name: "Create replacement proposal" }).click();
  await page.waitForURL(url => url.href !== caseUrl && /\/exceptions\/correction\/[a-f0-9-]{36}$/.test(url.pathname));
  const replacementUrl = page.url();
  await page.getByText("A different authorized staff member must decide this proposal.").waitFor();
  await screenshot(page, "replacement");
  await page.getByRole("link", { name: "Previous revision" }).click();
  await page.waitForURL(caseUrl);
  await page.getByText("Historical decision — not a current endorsement").waitFor();
  assert.equal(await page.getByRole("button", { name: "Record independent decision" }).count(), 0);
  await screenshot(page, "historical-decision");
  await page.getByRole("link", { name: "All revisions of this source" }).click();
  await page.getByRole("heading", { name: "Correction register", exact: true }).first().waitFor();
  await page.getByRole("link", { name: /^Revision 1 ·/ }).waitFor();
  await page.getByRole("link", { name: /^Revision 2 ·/ }).waitFor();
  await screenshot(page, "register");
  await page.getByLabel("Case status").selectOption("current");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await page.waitForURL(url => url.searchParams.get("status") === "current");
  await page.getByRole("link", { name: /^Revision 2 ·/ }).waitFor();
  assert.equal(await page.getByRole("link", { name: /^Revision 1 ·/ }).count(), 0);
  await independent.goto(replacementUrl);
  await independent.getByLabel("Independent decision", { exact: true }).selectOption("endorsed_for_external_review");
  await independent.getByLabel("Decision rationale (required)").fill("New independent review recorded.");
  await independent.locator('form[action="/api/exceptions/correction/decision"]').getByLabel("I understand this is a review-only proposal or decision, not an EVV correction.").check();
  await independent.getByRole("button", { name: "Record independent decision" }).click();
  await independent.getByText("New independent review recorded.", { exact: true }).waitFor();
  await screenshot(independent, "replacement-decision");
  assert.deepEqual(errors, []);
  console.log("Independent correction review and revision browser journey passed.");
} catch (error) {
  await screenshot(page, "requester-failure");
  await screenshot(independent, "reviewer-failure");
  throw error;
} finally {
  await browser.close();
}
