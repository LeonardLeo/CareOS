import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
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
  await independent.getByRole("link", { name: "Visit evidence reconciliation" }).click();
  await independent.getByText("Evidence investigation remains open", { exact: true }).first().waitFor();
  const reconciliationUrl = independent.url();
  await screenshot(independent, "reconciliation-blocked");

  const apiBase = "http://127.0.0.1:8100/v1";
  const headers = { Authorization: "Bearer " + process.env.WORKFORCE_BROWSER_SESSION };
  const reviewerHeaders = { Authorization: "Bearer " + process.env.CORRECTION_REVIEWER_SESSION };
  const secondSource = process.env.RECONCILIATION_OPEN_SOURCE;
  const close = await requester.request.post(apiBase + "/compliance-exceptions/" + secondSource + "/resolve", {
    headers, data: { note: "Reviewed second synthetic capture." },
  });
  assert.equal(close.status(), 200, await close.text());
  const second = await requester.request.post(apiBase + "/compliance-exceptions/" + secondSource + "/correction", {
    headers, data: {
      request_reference: randomUUID(),
      proposed_clock_in: new Date(start.getTime() - 600000).toISOString(),
      proposed_clock_out: end.toISOString(),
      reason: "Synthetic alternative proposed time.",
      review_only_acknowledged: true,
    },
  });
  assert.equal(second.status(), 201, await second.text());
  const secondId = (await second.json()).case_id;
  const reviewed = await reviewer.request.post(apiBase + "/correction-cases/" + secondId + "/decision", {
    headers: reviewerHeaders, data: {
      outcome: "endorsed_for_external_review", note: "Synthetic alternate proposal review.",
      review_only_acknowledged: true,
    },
  });
  assert.equal(reviewed.status(), 200, await reviewed.text());
  await independent.goto(reconciliationUrl);
  await independent.getByText("Proposed times differ.", { exact: false }).waitFor();
  await independent.getByText("No outstanding snapshot blockers", { exact: true }).waitFor();
  await screenshot(independent, "reconciliation-mobile");
  await independent.setViewportSize({ width: 1440, height: 960 });
  await screenshot(independent, "reconciliation-desktop");
  await independent.getByLabel("Select an endorsed candidate").selectOption(secondId);
  await independent.getByLabel("Reconciliation rationale (required)").fill("Synthetic comparison reviewed; select the second proposal for separate external review only.");
  await independent.getByLabel("I confirm I reviewed the linked sources. This decision is not authorization to execute a correction.").check();
  await independent.getByRole("button", { name: "Record reconciliation decision" }).click();
  await independent.getByText("Decision matches current snapshot", { exact: true }).waitFor();
  await screenshot(independent, "reconciliation-decision");
  await independent.getByRole("link", { name: "Reconciliation decision history" }).click();
  await independent.getByRole("heading", { name: "Reconciliation decision history", exact: true, level: 1 }).waitFor();
  await screenshot(independent, "reconciliation-history");
  await independent.getByRole("link", { name: "Inspect recorded decision" }).click();
  await independent.getByRole("heading", { name: "Evidence snapshot at decision time", exact: true }).waitFor();
  await screenshot(independent, "reconciliation-snapshot");
  await independent.goto(reconciliationUrl);
  await independent.getByRole("link", { name: "Correction impact assessment" }).click();
  await independent.getByRole("heading", { name: "Correction impact assessment", level: 1 }).waitFor();
  await independent.getByText("No local EVV record", { exact: true }).waitFor();
  await independent.getByRole("heading", { name: "Execution unavailable", exact: true }).waitFor();
  await screenshot(independent, "impact-desktop");
  await independent.setViewportSize({ width: 390, height: 844 });
  await screenshot(independent, "impact-mobile");
  await independent.getByLabel("Assessment handoff rationale (required)").fill("Synthetic internal handoff; external verification and financial assessment remain outstanding.");
  await independent.getByLabel("I confirm this is an internal review record only. It does not authorize or transmit a correction.").check();
  await independent.getByRole("button", { name: "Record internal assessment handoff" }).click();
  await independent.getByText("Handoff matches current assessment", { exact: true }).waitFor();
  await screenshot(independent, "impact-handoff");
  await independent.getByRole("link", { name: "Assessment handoff history" }).click();
  await independent.getByRole("heading", { name: "Assessment handoff history", level: 1 }).waitFor();
  await independent.getByRole("link", { name: "Inspect recorded handoff" }).click();
  await independent.getByRole("heading", { name: "Recorded assessment snapshot", level: 1 }).waitFor();
  await independent.getByRole("heading", { name: "Execution unavailable", exact: true }).waitFor();
  assert.equal(await independent.getByRole("button", { name: "Record internal assessment handoff" }).count(), 0);
  await screenshot(independent, "impact-history");
  assert.deepEqual(errors, []);
  console.log("Independent correction review, revision and reconciliation browser journey passed.");
} catch (error) {
  await screenshot(page, "requester-failure");
  await screenshot(independent, "reviewer-failure");
  throw error;
} finally {
  await browser.close();
}
