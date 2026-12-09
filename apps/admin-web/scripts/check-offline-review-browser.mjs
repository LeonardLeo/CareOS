import assert from "node:assert/strict";
import { chromium } from "playwright";

const adminBase = "http://127.0.0.1:3100";
const apiBase = "http://127.0.0.1:8100";
const mobileBase = "http://127.0.0.1:3001";
const output = "workforce-browser-artifacts";
const browser = await chromium.launch({ headless: true });
const mobileContext = await browser.newContext({
  viewport: { width: 390, height: 844 },
  locale: "en-US",
  timezoneId: process.env.DISPUTE_TIMEZONE,
  geolocation: { latitude: 40.7128, longitude: -74.0060 },
  permissions: ["geolocation"],
});
const adminContext = await browser.newContext({ viewport: { width: 1440, height: 960 }, locale: "en-US" });
await mobileContext.addInitScript(token => {
  sessionStorage.setItem("careos:access", token);
  localStorage.setItem("careos:locale", "en");
}, process.env.DISPUTE_ORIGINAL_TOKEN);
await adminContext.addCookies([
  { name: "careos_access", value: process.env.WORKFORCE_BROWSER_SESSION, url: adminBase, httpOnly: true },
  { name: "careos_locale", value: "en", url: adminBase },
]);
const mobile = await mobileContext.newPage();
const admin = await adminContext.newPage();
const errors = [];
mobile.on("pageerror", e => errors.push(e.message));
admin.on("pageerror", e => errors.push(e.message));
const visit = process.env.DISPUTE_VISIT;
try {
  await mobile.goto(mobileBase);
  await mobile.getByRole("button", { name: /Synthetic Disputed Visit/ }).click();
  await mobileContext.setOffline(true);
  await mobile.getByRole("button", { name: "Clock in", exact: true }).click();
  await mobile.getByRole("button", { name: "Clock out", exact: true }).waitFor();
  await mobile.getByRole("button", { name: "Clock out", exact: true }).click();
  await mobile.getByText("2 waiting to send", { exact: true }).waitFor();
  await mobile.screenshot({ path: output + "/offline-dispute-captured.png", fullPage: true });
  const replacement = await adminContext.request.post(apiBase + "/v1/visits/" + visit + "/assign", {
    headers: { Authorization: "Bearer " + process.env.WORKFORCE_BROWSER_SESSION },
    data: {
      caregiver_id: process.env.DISPUTE_REPLACEMENT,
      expected_caregiver_id: process.env.WORKFORCE_CAREGIVER,
      replacement_reason: "Synthetic replacement while device offline",
    },
  });
  assert.equal(replacement.status(), 200, await replacement.text());
  await mobileContext.setOffline(false);
  await mobile.getByText("Evidence received for review (2)", { exact: true }).waitFor({ timeout: 45000 });
  await mobile.getByText("Evidence received for review (2)", { exact: true }).click();
  await mobile.getByText(/The office received these records/).waitFor();
  await mobile.screenshot({ path: output + "/offline-dispute-receipts.png", fullPage: true });
  await admin.goto(adminBase + "/exceptions");
  const reviews = admin.getByRole("link", { name: "Review submitted evidence" });
  await reviews.first().waitFor();
  assert.equal(await reviews.count(), 2);
  await admin.screenshot({ path: output + "/offline-dispute-queue.png", fullPage: true });
  await reviews.first().click();
  await admin.getByRole("heading", { name: "Disputed offline care evidence" }).waitFor();
  await admin.getByText("40.7128, -74.006", { exact: true }).waitFor();
  await admin.screenshot({ path: output + "/offline-dispute-review.png", fullPage: true });
  await admin.locator("#offline-note").fill("Synthetic review completed. No change to accepted EVV.");
  await admin.getByRole("button", { name: "Record review and close case" }).click();
  await admin.getByRole("link", { name: "Review submitted evidence" }).waitFor();
  assert.equal(await admin.getByRole("link", { name: "Review submitted evidence" }).count(), 1);
  assert.deepEqual(errors, []);
  console.log("Offline evidence dispute journey passed: offline capture, replacement, receipt, review and closure.");
} catch (error) {
  await mobile.screenshot({ path: output + "/offline-dispute-mobile-failure.png", fullPage: true });
  await admin.screenshot({ path: output + "/offline-dispute-admin-failure.png", fullPage: true });
  throw error;
} finally {
  await browser.close();
}
