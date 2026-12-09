import assert from "node:assert/strict";
import { chromium } from "playwright";

const base = "http://127.0.0.1:3100";
const output = "workforce-browser-artifacts";
const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 960 }, locale: "en-US" });
await context.addCookies([
  { name: "careos_access", value: process.env.WORKFORCE_BROWSER_SESSION, url: base, httpOnly: true },
  { name: "careos_locale", value: "en", url: base },
]);
const page = await context.newPage();
const errors = [];
page.on("pageerror", error => errors.push(error.message));
const screenshot = (suffix) => page.screenshot({ path: `${output}/assisted-recovery-${suffix}.png`, fullPage: true });
try {
  await page.goto(base + "/exceptions");
  await page.getByRole("link", { name: "Record recovery report" }).click();
  await page.getByRole("heading", { name: "Record recovery report" }).waitFor();
  await page.getByLabel("Office case reference", { exact: true }).fill("SYNTHETIC-RECOVERY-01");
  await page.getByLabel("Reason assistance is needed").selectOption("unlinked_evidence");
  await page.getByLabel("Recovery context and next steps").fill("Preserve device; arrange authorized inspection.");
  await screenshot("desktop-intake");
  await page.setViewportSize({ width: 390, height: 844 });
  const submit = page.getByRole("button", { name: "Record recovery report" });
  const bounds = await submit.boundingBox();
  assert.ok(bounds && bounds.x >= 0 && bounds.x + bounds.width <= 391);
  await screenshot("mobile-intake");
  await page.getByLabel("I understand this is an unverified staff report, not accepted evidence.").check();
  await submit.click();
  await page.waitForURL(/\/exceptions\/recovery\/[a-f0-9-]{36}$/);
  const caseUrl = page.url();
  await page.getByRole("heading", { name: "Assisted offline evidence recovery" }).waitFor();
  await page.getByText("synthetic-recovery-01", { exact: true }).waitFor();
  assert.equal(await page.getByText("Not established", { exact: true }).count(), 2);
  await page.getByLabel("Candidate visit UUID").fill(process.env.RECOVERY_ASSOCIATION_VISIT);
  await page.getByLabel("Association rationale (required)").fill("Synthetic investigation identified the candidate visit.");
  await page.getByLabel("I understand this association is for review only, not verification of identity or care delivery.").check();
  await page.getByRole("button", { name: "Request independent association review" }).click();
  await page.getByText("Candidate association awaits independent review", { exact: true }).waitFor();
  await page.getByText("A different authorized senior staff member must review the candidate.").waitFor();
  await screenshot("association-pending");
  assert.equal(await page.getByRole("button", { name: "Document outcome and close report" }).count(), 0);
  const reviewerContext = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: "en-US" });
  await reviewerContext.addCookies([
    { name: "careos_access", value: process.env.CORRECTION_REVIEWER_SESSION, url: base, httpOnly: true },
    { name: "careos_locale", value: "en", url: base },
  ]);
  const reviewer = await reviewerContext.newPage();
  reviewer.on("pageerror", error => errors.push(error.message));
  await reviewer.goto(caseUrl);
  await reviewer.getByLabel("Association decision").selectOption("confirmed");
  await reviewer.getByLabel("Association rationale (required)").fill("Independent synthetic association review; identity remains unverified.");
  await reviewer.getByLabel("I understand this association is for review only, not verification of identity or care delivery.").check();
  await reviewer.screenshot({ path: output + "/assisted-recovery-association-review.png", fullPage: true });
  await reviewer.getByRole("button", { name: "Record association decision" }).click();
  await reviewer.getByText("Administrative association confirmed", { exact: true }).waitFor();
  await reviewer.screenshot({ path: output + "/assisted-recovery-association-confirmed.png", fullPage: true });
  await reviewerContext.close();
  await page.goto(caseUrl);
  await page.getByText("Administrative association confirmed", { exact: true }).waitFor();
  await screenshot("mobile-report");
  await page.setViewportSize({ width: 1440, height: 960 });
  await screenshot("desktop-report");
  assert.equal(await page.getByLabel("External artifact reference").count(), 0);
  await page.getByLabel("Event type").selectOption("external_artifact_registered");
  await page.locator("#event-note").fill("Synthetic external evidence reference.");
  await page.getByLabel("External artifact reference").fill("artifact-01");
  await page.getByLabel("Reported SHA-256 digest").fill("a".repeat(64));
  await page.getByLabel("External custodian reference").fill("office-01");
  await page.getByLabel("Event type").selectOption("external_transfer_recorded");
  await page.getByLabel("Previous custodian reference (transfer only)").fill("unknown-office");
  await page.getByRole("button", { name: "Record investigation event" }).click();
  await page.getByText(/Event not confirmed. Your entries are still here/).waitFor();
  assert.equal(await page.locator("#event-note").inputValue(), "Synthetic external evidence reference.");
  assert.equal(await page.getByLabel("External artifact reference").inputValue(), "artifact-01");
  await page.getByLabel("Event type").selectOption("external_artifact_registered");
  await page.getByRole("button", { name: "Record investigation event" }).click();
  await page.getByText("Synthetic external evidence reference.", { exact: true }).waitFor();
  await screenshot("custody-log");
  await page.getByLabel("Administrative disposition").selectOption("external_followup");
  await page.getByLabel("Documented outcome (required)", { exact: true }).fill("Authorized office follow-up arranged.");
  await page.getByRole("button", { name: "Document outcome and close report" }).click();
  await page.waitForURL("**/exceptions?resolved=*");
  await page.getByRole("link", { name: "Recovery case history" }).click();
  await page.getByLabel("Case status").selectOption("closed");
  await page.getByLabel("Find by exact office reference").fill("SYNTHETIC-RECOVERY-01");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await page.getByRole("link", { name: "synthetic-recovery-01" }).waitFor();
  await screenshot("history");
  await page.getByRole("link", { name: "synthetic-recovery-01" }).click();
  await page.waitForURL(caseUrl);
  await page.getByText("Report closed administratively. This does not establish recovery or change accepted EVV.", { exact: true }).waitFor();
  await screenshot("closed");
  assert.deepEqual(errors, []);
  console.log("Assisted recovery browser journey passed: unlinked report, review, and closure.");
} catch (error) {
  await screenshot("failure");
  throw error;
} finally {
  await browser.close();
}
