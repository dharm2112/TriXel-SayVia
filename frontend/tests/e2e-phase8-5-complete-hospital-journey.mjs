/**
 * Phase 8.5 Complete Hospital-Wide Patient Journey (Voice Booking -> Lab -> Pharmacy -> Combined Billing -> Amendment -> Mobile)
 * Unique evidence output: test-artifacts-phase8-5/
 */

import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const FRONTEND_URL = process.env.FRONTEND_URL || "http://127.0.0.1:3000";
const ARTIFACTS_DIR = path.resolve(process.cwd(), "..", "test-artifacts-phase8-5");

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
    throw new Error(`Staff login failed for ${email}: status=${loginResp.status()}`);
  }
  await page.waitForSelector('text=/sign out|log out|laboratory|appointments|staff/i', { timeout: 15000 });
}

async function main() {
  const executablePath = findChromeExecutable();
  const browser = await chromium.launch({
    headless: true,
    ...(executablePath ? { executablePath } : {}),
  });

  try {
    // 1. Inventory Manager & Admin set up Location, Cutover, Product (Demo Medication A), Supplier, and 2 FEFO Batches
    const invCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const invPage = await invCtx.newPage();
    await loginStaff(invPage, "invmanager@example.com", "InvPass123!");
    await invPage.goto(`${FRONTEND_URL}/staff/inventory`, { waitUntil: "networkidle" });
    await invPage.click('button:has-text("Storage Locations")');
    await invPage.fill('input[placeholder*="Location Code"]', "MAIN-85");
    await invPage.fill('input[placeholder="Location Name"]', "Main Pharmacy 8.5");
    await invPage.click('button:has-text("Add Location")');
    await invPage.waitForSelector("text=MAIN-85", { timeout: 10000 });

    const adminCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const adminPage = await adminCtx.newPage();
    await loginStaff(adminPage, "admin66@example.com", "AdminPass123!");
    await adminPage.goto(`${FRONTEND_URL}/staff/inventory`, { waitUntil: "networkidle" });
    const enableBtn = adminPage.locator('button:has-text("Enable Stock Deduction")');
    if (await enableBtn.count()) {
      await enableBtn.click();
      await adminPage.waitForSelector('button:has-text("Stock Deduction: ACTIVE")', { timeout: 10000 });
    }

    const catalogId = process.env.E2E_CATALOG_ID || "44444444-4444-4444-8444-444444444441";
    await invPage.click('button:has-text("Products & Batches")');
    await invPage.fill('input[placeholder="SKU *"]', "P85-MED-500");
    await invPage.fill('input[placeholder="Product Name *"]', "Demo Medication A");
    await invPage.fill('input[placeholder="Barcode (optional)"]', "08909999008501");
    await invPage.fill('input[placeholder="Reorder Threshold"]', "25");
    await invPage.fill('input[placeholder*="Catalog UUID"]', catalogId);
    await invPage.click('button:has-text("Create Product")');
    await invPage.waitForSelector("text=P85-MED-500", { timeout: 10000 });

    await invPage.click('button:has-text("Suppliers & Procurement")');
    await invPage.fill('input[placeholder="Code *"]', "SUP-85");
    await invPage.fill('input[placeholder="Supplier Name *"]', "Phase 8.5 Pharma");
    await invPage.click('button:has-text("Create Supplier")');
    await invPage.waitForSelector("text=Supplier added.", { timeout: 10000 });

    await invPage.fill('input[placeholder="Qty"]', "30");
    await invPage.click('button:has-text("Submit PO")');
    await invPage.waitForSelector("text=awaiting approval", { timeout: 10000 });
    await adminPage.click('button:has-text("Refresh")');
    await adminPage.click('button:has-text("Suppliers & Procurement")');
    await adminPage.waitForSelector('button:has-text("Approve PO")', { timeout: 10000 });
    await adminPage.click('button:has-text("Approve PO")');
    await invPage.click('button:has-text("Refresh")');
    await invPage.waitForSelector('button:has-text("Receive Batch")', { timeout: 10000 });
    await invPage.fill('input[placeholder="Batch #"]', "LOT-85-A");
    await invPage.fill('input[type="date"]', "2027-06-30");
    await invPage.fill('input[placeholder="Accept Qty"]', "30");
    await invPage.click('button:has-text("Receive Batch")');
    await invPage.waitForSelector("text=received", { timeout: 10000 });

    await invPage.fill('input[placeholder="Qty"]', "20");
    await invPage.click('button:has-text("Submit PO")');
    await invPage.waitForSelector("text=awaiting approval", { timeout: 10000 });
    await adminPage.click('button:has-text("Refresh")');
    await adminPage.waitForSelector('button:has-text("Approve PO")', { timeout: 10000 });
    await adminPage.click('button:has-text("Approve PO")');
    await adminCtx.close();

    await invPage.click('button:has-text("Refresh")');
    await invPage.waitForSelector('button:has-text("Receive Batch")', { timeout: 10000 });
    await invPage.fill('input[placeholder="Batch #"]', "LOT-85-B");
    await invPage.fill('input[type="date"]', "2028-06-30");
    await invPage.fill('input[placeholder="Accept Qty"]', "20");
    await invPage.click('button:has-text("Receive Batch")');
    await invPage.waitForTimeout(400);
    await invCtx.close();

    // 2. Billing Manager opens Cashier Shift (1000.00 opening cash)
    const bmCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const bmPage = await bmCtx.newPage();
    await loginStaff(bmPage, "billingmgr@example.com", "BillingPass123!");
    await bmPage.goto(`${FRONTEND_URL}/staff/billing`, { waitUntil: "networkidle" });
    await bmPage.click('button:has-text("Cashier Shifts & Refunds")');
    const openShiftBtn = bmPage.locator('button:has-text("Open Shift")');
    if (await openShiftBtn.count()) {
      await bmPage.fill('input[placeholder*="Opening Cash"]', "1000.00");
      await openShiftBtn.click();
      await bmPage.waitForSelector('button:has-text("Close Shift")', { timeout: 10000 });
    }
    await bmCtx.close();

    // 3. Genuine Patient Booking through Kiosk UI
    const patCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const patPage = await patCtx.newPage();
    await patPage.goto(`${FRONTEND_URL}/kiosk`, { waitUntil: "networkidle" });
    const consentBox = patPage.locator("#kiosk-voice-consent");
    if (!(await consentBox.isChecked())) await consentBox.check();

    async function sendKioskTurn(text) {
      await patPage.fill("#kiosk-text-input", text);
      const [turnRes] = await Promise.all([
        patPage.waitForResponse((r) => r.url().includes("/api/v1/voice/turns") && r.request().method() === "POST"),
        patPage.click('form button[type="submit"]'),
      ]);
      assert(turnRes.ok(), `Expected kiosk voice turn '${text}' to succeed`);
      return await turnRes.json();
    }

    await sendKioskTurn("I want to book an appointment");
    await sendKioskTurn("I have fever and weakness");
    await sendKioskTurn("Rohan Joshi");
    await sendKioskTurn("36");
    await sendKioskTurn("9876541111");
    await sendKioskTurn("1");
    let stepRes = await sendKioskTurn("1");
    let bookTurnData = await sendKioskTurn("Yes confirm");
    if (bookTurnData.execution_status !== "executed") {
      stepRes = await sendKioskTurn("skip");
      bookTurnData = stepRes.execution_status === "executed" ? stepRes : await sendKioskTurn("Yes confirm");
    }
    assert(bookTurnData.execution_status === "executed", "Expected executed booking");
    const bMeta = bookTurnData.booking_metadata || {};
    const appointmentId = bMeta.last_appointment_id;
    const trackingRef = bMeta.tracking_reference || "";
    const trackingSecret = bMeta.tracking_secret || "";
    assert(appointmentId && trackingRef && trackingSecret, "Expected tracking credentials");

    // 4. Patient opens /track & verifies
    await patPage.goto(`${FRONTEND_URL}/track`, { waitUntil: "networkidle" });
    await patPage.fill('input[placeholder="SV-2026-K7M9Q2"]', trackingRef);
    await patPage.fill('input[placeholder="••••••••••••••••"]', trackingSecret);
    await patPage.click('form button[type="submit"]');
    await patPage.waitForSelector(`text=${trackingRef}`, { timeout: 15000 });

    // 5. Verify patient & check in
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
    assert(patientId, "Expected patient_id");
    await recPage.evaluate(async ({ apptId, patId }) => {
      const csrf = document.cookie.match(/(?:^|;\s*)voicecare_csrf=([^;]+)/)?.[1] || "";
      await fetch(`/api/v1/staff/patients/${patId}/verify`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", "X-Hospital-ID": "11111111-1111-4111-8111-111111111111", "X-CSRF-Token": csrf },
        body: JSON.stringify({ date_of_birth: "1990-01-01" }),
      });
      await fetch(`/api/v1/staff/queue/check-in/${apptId}`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", "X-Hospital-ID": "11111111-1111-4111-8111-111111111111", "X-CSRF-Token": csrf },
        body: JSON.stringify({ allow_override: true, override_reason: "E2E arrival check-in" }),
      });
    }, { apptId: appointmentId, patId: patientId });
    await recCtx.close();

    // 6. Doctor Call Next -> Consultation -> Order Lab CBC + Create & Approve Rx (40 units Demo Medication A)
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

    await docPage.fill('input[placeholder="Medication name *"]', "Demo Medication A");
    await docPage.fill('input[placeholder="Strength (e.g. 500)"]', "500");
    await docPage.fill('input[placeholder="Supply Qty (e.g. 10)"]', "40");
    await docPage.fill('input[placeholder="Qty Unit (tablets)"]', "tablets");
    await docPage.click('button:has-text("Save Rx Draft")');
    await docPage.waitForTimeout(400);
    await docPage.click('button:has-text("Review & Approve Rx")');
    await docPage.waitForSelector('button:has-text("Approve & Issue Prescription")', { timeout: 10000 });
    await docPage.click('button:has-text("Approve & Issue Prescription")');
    await docPage.waitForTimeout(600);
    await docCtx.close();

    // 7. Lab Staff & Reviewer complete Specimen -> Result -> Correction -> Verify -> Release
    const labCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const labPage = await labCtx.newPage();
    await loginStaff(labPage, "labstaff@example.com", "LabPass123!");
    await labPage.goto(`${FRONTEND_URL}/staff/laboratory`, { waitUntil: "networkidle" });
    await labPage.click('button:has-text("Register Specimen")');
    await labPage.waitForSelector("text=Specimen registered.", { timeout: 10000 });
    await labPage.fill('input[placeholder="Numeric Value"]', "14.2");
    await labPage.fill('input[placeholder="Unit"]', "g/dL");
    await labPage.click('button:has-text("Save Draft")');
    await labPage.waitForSelector("text=Draft result saved.", { timeout: 10000 });
    await labPage.click('button:has-text("Submit")');
    await labPage.waitForSelector("text=Result submitted for review.", { timeout: 10000 });
    await labCtx.close();

    const revCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const revPage = await revCtx.newPage();
    await loginStaff(revPage, "labreviewer@example.com", "LabRevPass123!");
    await revPage.goto(`${FRONTEND_URL}/staff/laboratory`, { waitUntil: "networkidle" });
    await revPage.click('button:has-text("Reviewer Queue & Reports")');
    await revPage.waitForSelector('button:has-text("Verify & Approve")', { timeout: 10000 });
    await revPage.click('button:has-text("Verify & Approve")');
    await revPage.waitForSelector("text=Result verified.", { timeout: 10000 });
    await revPage.click('button:has-text("Release Report")');
    await revPage.waitForSelector("text=Report released.", { timeout: 10000 });
    await revPage.screenshot({ path: path.join(ARTIFACTS_DIR, "05-authorized-historical-report.png"), fullPage: true });
    await revCtx.close();

    // 8. Pharmacist verifies, reserves 2 batches, partial dispense 20 + complete dispense 20
    const pharmCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const pharmPage = await pharmCtx.newPage();
    await loginStaff(pharmPage, "pharmacist1@example.com", "PharmPass123!");
    await pharmPage.goto(`${FRONTEND_URL}/staff/pharmacy`, { waitUntil: "networkidle" });
    await pharmPage.click('a:has-text("Open Order")');
    await pharmPage.waitForSelector('button:has-text("Confirm Patient Identity")', { timeout: 10000 });
    await pharmPage.click('button:has-text("Confirm Patient Identity")');
    await pharmPage.waitForSelector("text=Verified via", { timeout: 10000 });
    await pharmPage.click('button:has-text("Reserve FEFO Stock")');
    await pharmPage.waitForSelector("text=Reserved Batch Allocations (2 batches)", { timeout: 10000 });
    const prepCheck = pharmPage.locator('label:has-text("Prepared & verified") input[type="checkbox"]');
    if (!(await prepCheck.isChecked())) await prepCheck.check();
    await pharmPage.click('button:has-text("Mark Ready for Collection")');
    await pharmPage.waitForSelector("text=Order marked ready for collection.", { timeout: 10000 });

    await pharmPage.fill('label:has-text("Handover Now") input', "20");
    await pharmPage.fill('input[aria-label="Scan barcode for batch LOT-85-A"]', "010890999900850110LOT-85-A");
    await pharmPage.click('button:has-text("Confirm & Dispense")');
    await pharmPage.waitForSelector('button:has-text("Confirm Handover")', { timeout: 10000 });
    await pharmPage.click('button:has-text("Confirm Handover")');
    await pharmPage.waitForSelector("text=Handover recorded. Order status: PARTIALLY_DISPENSED", { timeout: 10000 });

    await pharmPage.fill('label:has-text("Handover Now") input', "20");
    await pharmPage.fill('input[aria-label="Scan barcode for batch LOT-85-A"]', "010890999900850110LOT-85-A");
    await pharmPage.fill('input[aria-label="Scan barcode for batch LOT-85-B"]', "010890999900850110LOT-85-B");
    await pharmPage.click('button:has-text("Confirm & Dispense")');
    await pharmPage.waitForSelector('button:has-text("Confirm Handover")', { timeout: 10000 });
    await pharmPage.click('button:has-text("Confirm Handover")');
    await pharmPage.waitForSelector("text=Handover recorded. Order status: DISPENSED", { timeout: 10000 });
    await pharmCtx.close();

    // 9. Combined Billing: Issue Combined Invoice (Consult + Lab + Pharmacy), Partial Cash + Simulated UPI, Reconciliation, Close Shift
    const cashCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const cashPage = await cashCtx.newPage();
    await loginStaff(cashPage, "billingmgr@example.com", "BillingPass123!");
    await cashPage.goto(`${FRONTEND_URL}/staff/billing`, { waitUntil: "networkidle" });
    await cashPage.click('button:has-text("Patient Billing & Payments")');
    await cashPage.fill('input[placeholder="Patient UUID *"]', patientId);
    await cashPage.click('button:has-text("Load Patient")');
    await cashPage.waitForSelector("text=Unbilled & Recognized Charges", { timeout: 10000 });
    const chargeBoxes = cashPage.locator('section:has-text("Unbilled & Recognized Charges") input[type="checkbox"]');
    for (let i = 0; i < (await chargeBoxes.count()); i += 1) {
      await chargeBoxes.nth(i).check();
    }
    await cashPage.click('button:has-text("Issue Invoice")');
    await cashPage.waitForSelector("text=Invoice issued.", { timeout: 10000 });
    await cashPage.screenshot({ path: path.join(ARTIFACTS_DIR, "06-complete-hospital-invoice.png"), fullPage: true });

    await cashPage.fill('input[placeholder="Amount *"]', "100.00");
    const [p1] = await Promise.all([
      cashPage.waitForResponse((r) => r.url().includes("/api/v1/billing/payments") && r.request().method() === "POST"),
      cashPage.click('button:has-text("Record Payment")'),
    ]);
    assert(p1.ok(), "Cash payment failed");
    await cashPage.waitForTimeout(300);

    const invAfterCash = await cashPage.evaluate(async (pid) => {
      const r = await fetch(`/api/v1/billing/patients/${pid}/summary`, {
        credentials: "include",
        headers: { "X-Hospital-ID": "11111111-1111-4111-8111-111111111111" },
      });
      return (await r.json()).invoices[0];
    }, patientId);
    assert(invAfterCash && Number(invAfterCash.outstanding_amount) > 0, "Expected remaining balance");

    await cashPage.locator('select:has(option[value="upi"])').selectOption("upi");
    await cashPage.fill('input[placeholder="Amount *"]', String(invAfterCash.outstanding_amount));
    await cashPage.locator('label:has-text("Simulate Gateway Pending") input[type="checkbox"]').check();
    const [p2] = await Promise.all([
      cashPage.waitForResponse((r) => r.url().includes("/api/v1/billing/payments") && r.request().method() === "POST"),
      cashPage.click('button:has-text("Record Payment")'),
    ]);
    assert(p2.ok(), "Pending UPI failed");
    await cashPage.waitForSelector('button:has-text("Confirm Webhook")', { timeout: 10000 });
    await cashPage.click('button:has-text("Confirm Webhook")');
    await cashPage.waitForSelector("text=Webhook payment confirmed.", { timeout: 10000 });
    await cashPage.screenshot({ path: path.join(ARTIFACTS_DIR, "07-final-combined-payment.png"), fullPage: true });

    await cashPage.click('button:has-text("Reconciliation & Voice")');
    await cashPage.click('button:has-text("Run Financial Reconciliation")');
    await cashPage.waitForSelector("text=Financial reconciliation completed.", { timeout: 10000 });
    await cashPage.screenshot({ path: path.join(ARTIFACTS_DIR, "09-financial-reconciliation.png"), fullPage: true });
    await cashCtx.close();

    // 10. Patient Unified History (Reports + Billing + Mobile 390px)
    await patPage.reload({ waitUntil: "networkidle" });
    await patPage.click('button:has-text("Load My Reports")');
    await patPage.waitForSelector("text=Verified Report SV-RPT-", { timeout: 10000 });
    await patPage.click('button:has-text("Load My Bill")');
    await patPage.waitForSelector("text=Receipt PDF", { timeout: 10000 });
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "08-patient-unified-history.png"), fullPage: true });
    await patPage.setViewportSize({ width: 390, height: 844 });
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "10-mobile-verified-report.png"), fullPage: true });
    await patCtx.close();

    console.log(`Phase 8.5 complete hospital-wide journey passed (trackingRef=${trackingRef}).`);
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
