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
const restored = process.env.DISPUTE_RESTORE === "1";
const name = restored ? "offline-restoration" : "offline-dispute";
const screenshot = (page, suffix) => page.screenshot({ path: `${output}/${name}-${suffix}.png`, fullPage: true });
try {
  await admin.goto(adminBase + "/exceptions");
  await admin.getByRole("heading", { name: "Compliance exceptions", exact: true }).waitFor();
  const priorLinks = await admin.getByRole("link", { name: "Review submitted evidence" }).evaluateAll(links => links.map(link => link.getAttribute("href")));
  await mobile.goto(mobileBase);
  await mobile.getByRole("button", { name: /Synthetic Disputed Visit/ }).click();
  await mobileContext.setOffline(true);
  await mobile.getByRole("button", { name: "Clock in", exact: true }).click();
  await mobile.getByRole("button", { name: "Clock out", exact: true }).waitFor();
  await mobile.getByRole("button", { name: "Clock out", exact: true }).click();
  await mobile.getByText("2 waiting to send", { exact: true }).waitFor();
  await screenshot(mobile, "captured");
  const replacement = await adminContext.request.post(apiBase + "/v1/visits/" + visit + "/assign", {
    headers: { Authorization: "Bearer " + process.env.WORKFORCE_BROWSER_SESSION },
    data: {
      caregiver_id: process.env.DISPUTE_REPLACEMENT,
      expected_caregiver_id: process.env.WORKFORCE_CAREGIVER,
      replacement_reason: "Synthetic replacement while device offline",
    },
  });
  assert.equal(replacement.status(), 200, await replacement.text());
  if (restored) {
    const restore = await adminContext.request.post(apiBase + "/v1/visits/" + visit + "/assign", {
      headers: { Authorization: "Bearer " + process.env.WORKFORCE_BROWSER_SESSION },
      data: {
        caregiver_id: process.env.WORKFORCE_CAREGIVER,
        expected_caregiver_id: process.env.DISPUTE_REPLACEMENT,
        replacement_reason: "Synthetic restoration before reconnect",
      },
    });
    assert.equal(restore.status(), 200, await restore.text());
  }
  await mobileContext.setOffline(false);
  await mobile.getByText("Evidence received for review (2)", { exact: true }).waitFor({ timeout: 45000 });
  await mobile.getByText("Evidence received for review (2)", { exact: true }).click();
  await mobile.getByText(/The office received these records/).waitFor();
  if (restored) {
    // The current generation is an assigned visit, not the old queued clock-out.
    await mobile.getByRole("button", { name: "Clock in", exact: true }).waitFor();
  }
  await screenshot(mobile, "receipts");
  await admin.goto(adminBase + "/exceptions");
  const reviews = admin.getByRole("link", { name: "Review submitted evidence" });
  await reviews.nth(priorLinks.length + 1).waitFor();
  assert.equal(await reviews.count(), priorLinks.length + 2);
  const currentLinks = await reviews.evaluateAll(links => links.map(link => link.getAttribute("href")));
  const newLinks = currentLinks.filter(href => !priorLinks.includes(href));
  assert.equal(newLinks.length, 2);
  await screenshot(admin, "queue");
  await admin.goto(adminBase + newLinks[0]);
  await admin.getByRole("heading", { name: "Disputed offline care evidence" }).waitFor();
  await admin.getByText("40.7128, -74.006", { exact: true }).waitFor();
  const reported = admin.locator("dl > div").filter({ has: admin.getByText("Reported assignment generation", { exact: true }) });
  const received = admin.locator("dl > div").filter({ has: admin.getByText("Server generation when received", { exact: true }) });
  assert.equal(await reported.locator("dd").innerText(), "0");
  assert.equal(await received.locator("dd").innerText(), restored ? "2" : "1");
  await screenshot(admin, "review");
  await admin.locator("#offline-note").fill("Synthetic review completed. No change to accepted EVV.");
  await admin.getByRole("button", { name: "Record review and close case" }).click();
  await admin.waitForURL("**/exceptions?resolved=*");
  await admin.getByRole("link", { name: "Review submitted evidence" }).first().waitFor();
  assert.equal(await admin.getByRole("link", { name: "Review submitted evidence" }).count(), priorLinks.length + 1);
  assert.deepEqual(errors, []);
  console.log(`${name} journey passed: offline capture, assignment change, receipt, review and closure.`);
} catch (error) {
  await screenshot(mobile, "mobile-failure");
  await screenshot(admin, "admin-failure");
  throw error;
} finally {
  await browser.close();
}
