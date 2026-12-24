/**
 * Phase 8 Complete Patient-to-Diagnostics End-to-End Playwright Verification
 * Unique evidence output: test-artifacts-phase8/ (no duplicate screenshots of unchanged screens)
 */

import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const FRONTEND_URL = process.env.FRONTEND_URL || "http://127.0.0.1:3000";
const ARTIFACTS_DIR = path.resolve(process.cwd(), "..", "test-artifacts-phase8");

fs.mkdirSync(ARTIFACTS_DIR, { recursive: true });

function findChromeExecutable() {
  const localAppData = process.env.LOCALAPPDATA || "";
  const msPlaywright = path.join(localAppData, "ms-playwright");
  if (fs.existsSync(msPlaywright)) {
    for (const dir of fs.readdirSync(msPlaywright)) {
      if (dir.startsWith("chromium-")) {
        const candidate = path.join(msPlaywright, dir, "chrome-win64", "chrome.exe");
        if (fs.existsSync(candidate)) return candidate;
      }
    }
  }
  return undefined;
}

function assert(cond, msg) {
  if (!cond) throw new Error(`ASSERTION FAILED: ${msg}`);
}

async function loginStaff(page, email, password) {
  await page.goto(`${FRONTEND_URL}/staff`, { waitUntil: "networkidle" });
  await page.fill('input[type="email"]', email);
  await page.fill('input[type="password"]', password);
  const [loginResp] = await Promise.all([
    page.waitForResponse((r) => r.url().includes("/api/v1/auth/login")),
    page.click('button[type="submit"]'),
  ]);
  if (loginResp.status() !== 200) {
    throw new Error(`Staff login failed for ${email}: status=${loginResp.status()} body=${await loginResp.text()}`);
  }
  await page.waitForSelector('text=/sign out|log out|laboratory|appointments|staff/i', {
    timeout: 15000,
  });
}

async function main() {
  const executablePath = findChromeExecutable();
  const browser = await chromium.launch({
    headless: true,
    ...(executablePath ? { executablePath } : {}),
  });

  try {
    // 1. Billing Manager opens Cashier Shift
    const bmCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const bmPage = await bmCtx.newPage();
    await loginStaff(bmPage, "billingmgr@example.com", "BillingPass123!");
    await bmPage.goto(`${FRONTEND_URL}/staff/billing`, { waitUntil: "networkidle" });
    await bmPage.click('button:has-text("Cashier Shifts & Refunds")');
    const openShiftBtn = bmPage.locator('button:has-text("Open Shift")');
    if (await openShiftBtn.count()) {
      await bmPage.fill('input[placeholder*="Opening Cash"]', "500.00");
      await openShiftBtn.click();
      await bmPage.waitForSelector('button:has-text("Close Shift")', { timeout: 10000 });
    }
    await bmCtx.close();

    // 2. Genuine Patient Booking through Kiosk UI
    const patCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const patPage = await patCtx.newPage();
    await patPage.goto(`${FRONTEND_URL}/kiosk`, { waitUntil: "networkidle" });
    const consentBox = patPage.locator("#kiosk-voice-consent");
    if (!(await consentBox.isChecked())) {
      await consentBox.check();
    }

    async function sendKioskTurn(text) {
      await patPage.fill("#kiosk-text-input", text);
      const [turnRes] = await Promise.all([
        patPage.waitForResponse((r) => r.url().includes("/api/v1/voice/turns") && r.request().method() === "POST"),
        patPage.click('form button[type="submit"]'),
      ]);
      assert(turnRes.ok(), `Expected kiosk voice turn '${text}' to succeed, got ${turnRes.status()}`);
      return await turnRes.json();
    }

    await sendKioskTurn("I want to book an appointment");
    await sendKioskTurn("I have fever and fatigue");
    await sendKioskTurn("Kavya Desai");
    await sendKioskTurn("29");
    await sendKioskTurn("9876546666");
    await sendKioskTurn("1");
    let stepRes = await sendKioskTurn("1");
    let bookTurnData = await sendKioskTurn("Yes confirm");
    if (bookTurnData.execution_status !== "executed") {
      stepRes = await sendKioskTurn("skip");
      bookTurnData = stepRes.execution_status === "executed" ? stepRes : await sendKioskTurn("Yes confirm");
    }
    assert(bookTurnData.execution_status === "executed", `Expected executed booking, got ${bookTurnData.execution_status}`);
    const bMeta = bookTurnData.booking_metadata || {};
    const appointmentId = bMeta.last_appointment_id;
    const trackingRef = bMeta.tracking_reference || "";
    const trackingSecret = bMeta.tracking_secret || "";
    assert(appointmentId && trackingRef && trackingSecret, `Missing booking metadata: ${JSON.stringify(bMeta)}`);

    // 3. Patient opens /track & verifies session
    await patPage.goto(`${FRONTEND_URL}/track`, { waitUntil: "networkidle" });
    await patPage.fill('input[placeholder="SV-2026-K7M9Q2"]', trackingRef);
    await patPage.fill('input[placeholder="••••••••••••••••"]', trackingSecret);
    await patPage.click('form button[type="submit"]');
    await patPage.waitForSelector(`text=${trackingRef}`, { timeout: 15000 });

    // 4. Verify patient & check in
    const recCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const recPage = await recCtx.newPage();
    await loginStaff(recPage, "admin66@example.com", "AdminPass123!");
    const apptDetails = await recPage.evaluate(async (apptId) => {
      const r = await fetch(`/api/v1/staff/appointments/${apptId}`, {
        credentials: "include",
        headers: { "X-Hospital-ID": "11111111-1111-4111-8111-111111111111" },
      });
      return await r.json();
    }, appointmentId);
    const patientId = apptDetails.patient_id;
    assert(patientId, "Expected patient_id on appointment");
    await recPage.evaluate(async ({ apptId, patId }) => {
      const csrf = document.cookie.match(/(?:^|;\s*)voicecare_csrf=([^;]+)/)?.[1] || "";
      await fetch(`/api/v1/staff/patients/${patId}/verify`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", "X-Hospital-ID": "11111111-1111-4111-8111-111111111111", "X-CSRF-Token": csrf },
        body: JSON.stringify({ date_of_birth: "1997-01-01" }),
      });
      await fetch(`/api/v1/staff/queue/check-in/${apptId}`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", "X-Hospital-ID": "11111111-1111-4111-8111-111111111111", "X-CSRF-Token": csrf },
        body: JSON.stringify({ allow_override: true, override_reason: "E2E arrival check-in" }),
      });
    }, { apptId: appointmentId, patId: patientId });
    await recCtx.close();

    // 5. Doctor starts consultation & orders Complete Blood Count (CBC)
    const docCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const docPage = await docCtx.newPage();
    await loginStaff(docPage, "doctor@example.com", "DoctorPass123!");
    await docPage.goto(`${FRONTEND_URL}/staff/doctor`, { waitUntil: "networkidle" });
    const callNextBtn = docPage.locator('button:has-text("Call Next")');
    if ((await callNextBtn.count()) && (await callNextBtn.first().isEnabled())) {
      await callNextBtn.first().click();
      await docPage.waitForTimeout(400);
    }
    await docPage.locator('button:has-text("Start Consultation"), button:has-text("Open Consultation")').first().click();
    await docPage.waitForSelector('text=Diagnostics & Laboratory Investigations', { timeout: 15000 });
    await docPage.locator('label:has-text("Complete Blood Count") input[type="checkbox"]').check();
    await docPage.click('button:has-text("Confirm & Submit Diagnostic Order")');
    await docPage.waitForSelector("text=submitted.", { timeout: 10000 });
    await docPage.screenshot({ path: path.join(ARTIFACTS_DIR, "02-doctor-diagnostic-order.png"), fullPage: true });
    await docCtx.close();

    // 6. Lab Staff registers specimen, enters draft result, submits for review
    const labCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const labPage = await labCtx.newPage();
    await loginStaff(labPage, "labstaff@example.com", "LabPass123!");
    await labPage.goto(`${FRONTEND_URL}/staff/laboratory`, { waitUntil: "networkidle" });
    await labPage.waitForSelector("text=Laboratory & Diagnostics Portal", { timeout: 15000 });
    await labPage.screenshot({ path: path.join(ARTIFACTS_DIR, "01-laboratory-dashboard.png"), fullPage: true });

    await labPage.click('button:has-text("Register Specimen")');
    await labPage.waitForSelector("text=Specimen registered.", { timeout: 10000 });
    await labPage.screenshot({ path: path.join(ARTIFACTS_DIR, "04-specimen-registration.png"), fullPage: true });

    await labPage.fill('input[placeholder="Numeric Value"]', "14.2");
    await labPage.fill('input[placeholder="Unit"]', "g/dL");
    await labPage.fill('input[placeholder="Summary / Findings"]', "Initial hemoglobin measurement");
    await labPage.click('button:has-text("Save Draft")');
    await labPage.waitForSelector("text=Draft result saved.", { timeout: 10000 });
    await labPage.click('button:has-text("Submit")');
    await labPage.waitForSelector("text=Result submitted for review.", { timeout: 10000 });
    await labPage.screenshot({ path: path.join(ARTIFACTS_DIR, "05-result-entry.png"), fullPage: true });

    // 7. Lab Reviewer requests correction -> Lab Staff corrects & resubmits -> Reviewer verifies & releases
    const revCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const revPage = await revCtx.newPage();
    await loginStaff(revPage, "labreviewer@example.com", "LabRevPass123!");
    await revPage.goto(`${FRONTEND_URL}/staff/laboratory`, { waitUntil: "networkidle" });
    await revPage.click('button:has-text("Reviewer Queue & Reports")');
    await revPage.waitForSelector('button:has-text("Request Correction")', { timeout: 10000 });
    await revPage.fill('input[placeholder*="Reviewer comment"]', "Recheck decimal precision");
    await revPage.click('button:has-text("Request Correction")');
    await revPage.waitForSelector("text=Correction requested.", { timeout: 10000 });
    await revPage.screenshot({ path: path.join(ARTIFACTS_DIR, "06-reviewer-correction-request.png"), fullPage: true });

    // Lab Staff corrects & resubmits
    await labPage.click('button:has-text("Refresh")');
    await labPage.waitForSelector("text=Recheck decimal precision", { timeout: 10000 });
    await labPage.fill('input[placeholder="Numeric Value"]', "14.5");
    await labPage.click('button:has-text("Save Draft")');
    await labPage.waitForSelector("text=Draft result saved.", { timeout: 10000 });
    await labPage.click('button:has-text("Submit")');
    await labPage.waitForSelector("text=Result submitted for review.", { timeout: 10000 });
    await labCtx.close();

    // Reviewer approves & releases
    await revPage.click('button:has-text("Refresh")');
    await revPage.waitForSelector('button:has-text("Verify & Approve")', { timeout: 10000 });
    await revPage.click('button:has-text("Verify & Approve")');
    await revPage.waitForSelector("text=Result verified.", { timeout: 10000 });
    await revPage.screenshot({ path: path.join(ARTIFACTS_DIR, "07-authorized-report-review.png"), fullPage: true });

    await revPage.click('button:has-text("Release Report")');
    await revPage.waitForSelector("text=Report released.", { timeout: 10000 });
    await revPage.screenshot({ path: path.join(ARTIFACTS_DIR, "08-released-report.png"), fullPage: true });

    // 8. Patient tracking verifies released report & downloads PDF
    await patPage.reload({ waitUntil: "networkidle" });
    await patPage.click('button:has-text("Load My Reports")');
    await patPage.waitForSelector("text=Verified Report SV-RPT-", { timeout: 10000 });
    const rptHref = await patPage.locator('a:has-text("Download Report PDF")').first().getAttribute("href");
    assert(rptHref && rptHref.includes("/api/v1/laboratory/patient/reports/"), `Expected patient report PDF link, got ${rptHref}`);
    const pdfRes = await patPage.evaluate(async (href) => {
      const r = await fetch(href);
      return { status: r.status, head: (await r.text()).slice(0, 5) };
    }, rptHref);
    assert(pdfRes.status === 200 && pdfRes.head === "%PDF-", `Patient report PDF failed: ${JSON.stringify(pdfRes)}`);
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "09-patient-diagnostic-tracking.png"), fullPage: true });

    // 9. Billing for laboratory charge
    const cashCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const cashPage = await cashCtx.newPage();
    await loginStaff(cashPage, "billingmgr@example.com", "BillingPass123!");
    await cashPage.goto(`${FRONTEND_URL}/staff/billing`, { waitUntil: "networkidle" });
    await cashPage.click('button:has-text("Patient Billing & Payments")');
    await cashPage.fill('input[placeholder="Patient UUID *"]', patientId);
    await cashPage.click('button:has-text("Load Patient")');
    await cashPage.waitForSelector("text=Complete Blood Count", { timeout: 10000 });
    const chargeBoxes = cashPage.locator('section:has-text("Unbilled & Recognized Charges") input[type="checkbox"]');
    for (let i = 0; i < (await chargeBoxes.count()); i += 1) {
      await chargeBoxes.nth(i).check();
    }
    await cashPage.click('button:has-text("Issue Invoice")');
    await cashPage.waitForSelector("text=Invoice issued.", { timeout: 10000 });
    await cashPage.fill('input[placeholder="Amount *"]', "100.00");
    const [payRes] = await Promise.all([
      cashPage.waitForResponse((r) => r.url().includes("/api/v1/billing/payments") && r.request().method() === "POST"),
      cashPage.click('button:has-text("Record Payment")'),
    ]);
    assert(payRes.ok(), `Expected payment POST to succeed, got ${payRes.status()}`);
    await cashPage.waitForTimeout(400);
    await cashPage.screenshot({ path: path.join(ARTIFACTS_DIR, "12-laboratory-billing-integration.png"), fullPage: true });
    await cashCtx.close();

    // 10. Report amendment -> patient sees v2 -> mobile screenshot
    await revPage.fill('input[placeholder*="Amendment reason"]', "Add verified clinical note");
    await revPage.click('button:has-text("Amend Report")');
    await revPage.waitForSelector("text=Report amended.", { timeout: 10000 });
    await revPage.screenshot({ path: path.join(ARTIFACTS_DIR, "13-report-amendment.png"), fullPage: true });
    await revCtx.close();

    await patPage.reload({ waitUntil: "networkidle" });
    await patPage.click('button:has-text("Load My Reports")');
    await patPage.waitForSelector("text=v2 (amended)", { timeout: 10000 });
    await patPage.setViewportSize({ width: 390, height: 844 });
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "15-mobile-diagnostic-report.png"), fullPage: true });
    await patCtx.close();

    console.log(`Phase 8 genuine E2E patient-to-diagnostics passed (trackingRef=${trackingRef}).`);
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
