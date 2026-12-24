/**
 * Phase 7.5 Complete Patient-to-Payment & Financial Hardening End-to-End Playwright Verification
 * Evidence output: test-artifacts-phase7-5/
 */

import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const FRONTEND_URL = process.env.FRONTEND_URL || "http://127.0.0.1:3000";
const ARTIFACTS_DIR = path.resolve(process.cwd(), "..", "test-artifacts-phase7-5");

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
  await page.waitForSelector('button:has-text("Sign out"), button:has-text("Log out"), a[href="/staff/appointments"], a[href="/staff/pharmacy"], a[href="/staff/inventory"]', {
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
    // 1. Inventory Manager & Admin set up Location, Cutover, Product (Demo Medication A), Supplier, and 2 FEFO Batches
    const invCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const invPage = await invCtx.newPage();
    await loginStaff(invPage, "invmanager@example.com", "InvPass123!");
    await invPage.goto(`${FRONTEND_URL}/staff/inventory`, { waitUntil: "networkidle" });
    await invPage.waitForSelector("text=Pharmacy Inventory", { timeout: 15000 });

    await invPage.click('button:has-text("Storage Locations")');
    await invPage.fill('input[placeholder*="Location Code"]', "MAIN-75");
    await invPage.fill('input[placeholder="Location Name"]', "Main Pharmacy 7.5");
    await invPage.click('button:has-text("Add Location")');
    await invPage.waitForSelector("text=MAIN-75", { timeout: 10000 });

    const adminCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const adminPage = await adminCtx.newPage();
    await loginStaff(adminPage, "admin66@example.com", "AdminPass123!");
    await adminPage.goto(`${FRONTEND_URL}/staff/inventory`, { waitUntil: "networkidle" });
    await adminPage.waitForSelector("text=Pharmacy Inventory", { timeout: 15000 });
    const enableBtn = adminPage.locator('button:has-text("Enable Stock Deduction")');
    if (await enableBtn.count()) {
      await enableBtn.click();
      await adminPage.waitForSelector('button:has-text("Stock Deduction: ACTIVE")', { timeout: 10000 });
    }

    let catalogId = process.env.E2E_CATALOG_ID || "";
    if (!catalogId) {
      catalogId = await invPage.evaluate(async () => {
        const res = await fetch("/api/v1/pharmacy/catalog", {
          credentials: "include",
          headers: { Accept: "application/json", "X-Hospital-ID": "11111111-1111-4111-8111-111111111111" },
        }).catch(() => null);
        if (!res || !res.ok) return "";
        const cats = await res.json();
        return Array.isArray(cats) && cats.length > 0 ? cats[0].catalog_id : "";
      });
    }
    assert(catalogId, "Expected medication catalog_id for Demo Medication A");

    await invPage.click('button:has-text("Products & Batches")');
    await invPage.fill('input[placeholder="SKU *"]', "P75-MED-500");
    await invPage.fill('input[placeholder="Product Name *"]', "Demo Medication A");
    await invPage.fill('input[placeholder="Barcode (optional)"]', "08909999007701");
    await invPage.fill('input[placeholder="Reorder Threshold"]', "25");
    if (catalogId) {
      await invPage.fill('input[placeholder*="Catalog UUID"]', catalogId);
    }
    await invPage.click('button:has-text("Create Product")');
    await invPage.waitForSelector("text=P75-MED-500", { timeout: 10000 });

    await invPage.click('button:has-text("Suppliers & Procurement")');
    await invPage.fill('input[placeholder="Code *"]', "SUP-75");
    await invPage.fill('input[placeholder="Supplier Name *"]', "Phase 7.5 Pharma");
    await invPage.click('button:has-text("Create Supplier")');
    await invPage.waitForSelector("text=Supplier added.", { timeout: 10000 });

    // PO 1: 30 units LOT-75-A
    await invPage.fill('input[placeholder="Qty"]', "30");
    await invPage.click('button:has-text("Submit PO")');
    await invPage.waitForSelector("text=awaiting approval", { timeout: 10000 });
    await adminPage.click('button:has-text("Refresh")');
    await adminPage.click('button:has-text("Suppliers & Procurement")');
    await adminPage.waitForSelector('button:has-text("Approve PO")', { timeout: 10000 });
    await adminPage.click('button:has-text("Approve PO")');
    await adminPage.waitForSelector('button:has-text("Receive Batch")', { timeout: 10000 });
    await invPage.click('button:has-text("Refresh")');
    await invPage.waitForSelector('button:has-text("Receive Batch")', { timeout: 10000 });
    await invPage.fill('input[placeholder="Batch #"]', "LOT-75-A");
    await invPage.fill('input[type="date"]', "2027-06-30");
    await invPage.fill('input[placeholder="Accept Qty"]', "30");
    await invPage.click('button:has-text("Receive Batch")');
    await invPage.waitForSelector("text=received", { timeout: 10000 });

    // PO 2: 20 units LOT-75-B
    await invPage.fill('input[placeholder="Qty"]', "20");
    await invPage.click('button:has-text("Submit PO")');
    await invPage.waitForSelector("text=awaiting approval", { timeout: 10000 });
    await adminPage.click('button:has-text("Refresh")');
    await adminPage.waitForSelector('button:has-text("Approve PO")', { timeout: 10000 });
    await adminPage.click('button:has-text("Approve PO")');
    await adminCtx.close();

    await invPage.click('button:has-text("Refresh")');
    await invPage.waitForSelector('button:has-text("Receive Batch")', { timeout: 10000 });
    await invPage.fill('input[placeholder="Batch #"]', "LOT-75-B");
    await invPage.fill('input[type="date"]', "2028-06-30");
    await invPage.fill('input[placeholder="Accept Qty"]', "20");
    await invPage.click('button:has-text("Receive Batch")');
    await invPage.waitForTimeout(500);
    await invCtx.close();

    // 2. Billing Manager configures consultation pricing and opens Cashier Shift
    const bmCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const bmPage = await bmCtx.newPage();
    await loginStaff(bmPage, "billingmgr@example.com", "BillingPass123!");
    await bmPage.goto(`${FRONTEND_URL}/staff/billing`, { waitUntil: "networkidle" });
    await bmPage.waitForSelector("text=Hospital Billing", { timeout: 15000 });
    await bmPage.screenshot({ path: path.join(ARTIFACTS_DIR, "01-billing-dashboard-initial.png"), fullPage: true });

    await bmPage.click('button:has-text("Catalog & Pricing")');
    await bmPage.fill('input[placeholder="Code *"]', "CONS-75");
    await bmPage.fill('input[placeholder="Display Name *"]', "Consultation Fee");
    await bmPage.selectOption("select", "consultation_new");
    await bmPage.click('button:has-text("Add Service")');
    await bmPage.waitForTimeout(400);
    await bmPage.fill('input[placeholder="Price (INR)"]', "500.00");
    await bmPage.click('button:has-text("Set Service Price")');
    await bmPage.waitForTimeout(400);

    await bmPage.click('button:has-text("Cashier Shifts & Refunds")');
    const openShiftBtn = bmPage.locator('button:has-text("Open Shift")');
    if (await openShiftBtn.count()) {
      await bmPage.fill('input[placeholder*="Opening Cash"]', "1000.00");
      await openShiftBtn.click();
      await bmPage.waitForSelector('button:has-text("Close Shift")', { timeout: 10000 });
    }
    await bmCtx.close();

    // 3. GENUINE PATIENT BOOKING THROUGH KIOSK VOICE/TEXT ASSISTANT UI
    const patCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const patPage = await patCtx.newPage();
    await patPage.goto(`${FRONTEND_URL}/kiosk`, { waitUntil: "networkidle" });
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "02-kiosk-home.png"), fullPage: true });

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
    await sendKioskTurn("I have fever and weakness");
    await sendKioskTurn("Aarav Mehta");
    await sendKioskTurn("34");
    await sendKioskTurn("9876547777");
    await sendKioskTurn("1");
    let stepRes = await sendKioskTurn("1");
    let bookTurnData = await sendKioskTurn("Yes confirm");
    if (bookTurnData.execution_status !== "executed") {
      stepRes = await sendKioskTurn("skip");
      if (stepRes.execution_status !== "executed") {
        bookTurnData = await sendKioskTurn("Yes confirm");
      } else {
        bookTurnData = stepRes;
      }
    }
    assert(
      bookTurnData.execution_status === "executed",
      `Expected executed booking, got ${bookTurnData.execution_status}: ${JSON.stringify(bookTurnData.decision)}`,
    );
    const bMeta = bookTurnData.booking_metadata || {};
    const appointmentId = bMeta.last_appointment_id;
    const tokenNumber = bMeta.last_token_number;
    const trackingRef = bMeta.tracking_reference || "";
    const trackingSecret = bMeta.tracking_secret || "";
    assert(appointmentId && tokenNumber && trackingRef && trackingSecret, `Expected appointmentId, tokenNumber, trackingRef & trackingSecret, got ${JSON.stringify(bMeta)}`);
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "03-kiosk-booking-confirmed.png"), fullPage: true });

    // Open Patient Tracker and verify using tracking_reference + tracking_secret (never in URL!)
    await patPage.goto(`${FRONTEND_URL}/track`, { waitUntil: "networkidle" });
    const trackRefInput = patPage.locator('input[placeholder="SV-2026-K7M9Q2"]');
    if (await trackRefInput.count()) {
      await trackRefInput.fill(trackingRef);
      await patPage.fill('input[placeholder="••••••••••••••••"]', trackingSecret);
      await patPage.click('form button[type="submit"]');
    }
    await patPage.waitForSelector(`text=${trackingRef}`, { timeout: 15000 });
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "04-patient-tracking-initial.png"), fullPage: true });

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
    assert(patientId, `Expected patient_id on appointment ${appointmentId}`);
    await recPage.evaluate(async ({ apptId, patId }) => {
      const csrf = document.cookie.match(/(?:^|;\s*)voicecare_csrf=([^;]+)/)?.[1] || "";
      await fetch(`/api/v1/staff/patients/${patId}/verify`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", "X-Hospital-ID": "11111111-1111-4111-8111-111111111111", "X-CSRF-Token": csrf },
        body: JSON.stringify({ date_of_birth: "1992-01-01" }),
      });
      await fetch(`/api/v1/staff/queue/check-in/${apptId}`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", "X-Hospital-ID": "11111111-1111-4111-8111-111111111111", "X-CSRF-Token": csrf },
        body: JSON.stringify({ allow_override: true, override_reason: "E2E arrival check-in" }),
      });
    }, { apptId: appointmentId, patId: patientId });
    await recCtx.close();

    // 5. Doctor Consultation & Rx Approval
    const docCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const docPage = await docCtx.newPage();
    await loginStaff(docPage, "doctor@example.com", "DoctorPass123!");
    await docPage.goto(`${FRONTEND_URL}/staff/doctor`, { waitUntil: "networkidle" });
    const callNextBtn = docPage.locator('button:has-text("Call Next")');
    if ((await callNextBtn.count()) && (await callNextBtn.first().isEnabled())) {
      await callNextBtn.first().click();
      await docPage.waitForTimeout(400);
    }
    const startBtn = docPage.locator('button:has-text("Start Consultation"), button:has-text("Open Consultation")').first();
    await startBtn.click();
    await docPage.waitForSelector('input[placeholder="Medication name *"]', { timeout: 15000 });
    await docPage.fill('input[placeholder="Medication name *"]', "Demo Medication A");
    await docPage.fill('input[placeholder="Strength (e.g. 500)"]', "500");
    await docPage.fill('input[placeholder="Supply Qty (e.g. 10)"]', "40");
    await docPage.fill('input[placeholder="Qty Unit (tablets)"]', "tablets");
    await docPage.click('button:has-text("Save Rx Draft")');
    await docPage.waitForTimeout(500);
    await docPage.click('button:has-text("Review & Approve Rx")');
    await docPage.waitForSelector('button:has-text("Approve & Issue Prescription")', { timeout: 10000 });
    await docPage.click('button:has-text("Approve & Issue Prescription")');
    await docPage.waitForTimeout(700);
    await docPage.screenshot({ path: path.join(ARTIFACTS_DIR, "05-doctor-rx-approved.png"), fullPage: true });
    await docCtx.close();

    // 6. Pharmacist Multi-Batch Reserve, Partial Dispense (20 LOT-75-A), Complete Dispense (10 LOT-75-A + 10 LOT-75-B)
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
    await pharmPage.fill('input[aria-label="Scan barcode for batch LOT-75-A"]', "010890999900770110LOT-75-A");
    await pharmPage.click('button:has-text("Confirm & Dispense")');
    await pharmPage.waitForSelector('button:has-text("Confirm Handover")', { timeout: 10000 });
    await pharmPage.click('button:has-text("Confirm Handover")');
    await pharmPage.waitForSelector("text=Handover recorded. Order status: PARTIALLY_DISPENSED", { timeout: 10000 });

    await pharmPage.fill('label:has-text("Handover Now") input', "20");
    await pharmPage.fill('input[aria-label="Scan barcode for batch LOT-75-A"]', "010890999900770110LOT-75-A");
    await pharmPage.fill('input[aria-label="Scan barcode for batch LOT-75-B"]', "010890999900770110LOT-75-B");
    await pharmPage.click('button:has-text("Confirm & Dispense")');
    await pharmPage.waitForSelector('button:has-text("Confirm Handover")', { timeout: 10000 });
    await pharmPage.click('button:has-text("Confirm Handover")');
    await pharmPage.waitForSelector("text=Handover recorded. Order status: DISPENSED", { timeout: 10000 });
    await pharmPage.screenshot({ path: path.join(ARTIFACTS_DIR, "06-pharmacy-dispensed.png"), fullPage: true });
    await pharmCtx.close();

    // 7. Billing Workspace: Issue Invoice, Partial Cash + Pending UPI + Webhook Confirmation, PDF check, 2-step Refund, Reconciliation, Shift Close
    const cashCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const cashPage = await cashCtx.newPage();
    await loginStaff(cashPage, "billingmgr@example.com", "BillingPass123!");
    await cashPage.goto(`${FRONTEND_URL}/staff/billing`, { waitUntil: "networkidle" });
    await cashPage.click('button:has-text("Patient Billing & Payments")');
    await cashPage.fill('input[placeholder="Patient UUID *"]', patientId);
    await cashPage.click('button:has-text("Load Patient")');
    await cashPage.waitForSelector("text=Unbilled & Recognized Charges", { timeout: 10000 });
    await cashPage.screenshot({ path: path.join(ARTIFACTS_DIR, "07-billing-patient-charges.png"), fullPage: true });

    const chargeBoxes = cashPage.locator('section:has-text("Unbilled & Recognized Charges") input[type="checkbox"]');
    const boxCount = await chargeBoxes.count();
    for (let i = 0; i < boxCount; i += 1) {
      await chargeBoxes.nth(i).check();
    }
    await cashPage.click('button:has-text("Issue Invoice")');
    await cashPage.waitForSelector("text=Invoice issued.", { timeout: 10000 });
    await cashPage.screenshot({ path: path.join(ARTIFACTS_DIR, "08-billing-invoice-issued.png"), fullPage: true });

    // 7a. Collect partial cash payment (100.00)
    await cashPage.fill('input[placeholder="Amount *"]', "100.00");
    const [cashPayRes] = await Promise.all([
      cashPage.waitForResponse((r) => r.url().includes("/api/v1/billing/payments") && r.request().method() === "POST"),
      cashPage.click('button:has-text("Record Payment")'),
    ]);
    assert(cashPayRes.ok(), `Expected cash payment POST to succeed, got ${cashPayRes.status()}`);
    const cashPayJson = await cashPayRes.json();
    const cashPaymentId = cashPayJson.payment_id;
    assert(cashPaymentId, "Expected payment_id from cash payment");

    // 7b. Verify remaining balance via API & collect via Simulated Pending UPI + Webhook
    const summaryAfterCash = await cashPage.evaluate(async (pid) => {
      const r = await fetch(`/api/v1/billing/patients/${pid}/summary`, {
        credentials: "include",
        headers: { "X-Hospital-ID": "11111111-1111-4111-8111-111111111111" },
      });
      return await r.json();
    }, patientId);
    const inv = summaryAfterCash.invoices[0];
    assert(inv && Number(inv.outstanding_amount) > 0, `Expected positive outstanding_amount after partial cash, got ${JSON.stringify(inv)}`);
    const remainingDue = inv.outstanding_amount;

    await cashPage.locator('select:has(option[value="upi"])').selectOption("upi");
    await cashPage.fill('input[placeholder="Amount *"]', String(remainingDue));
    await cashPage.locator('label:has-text("Simulate Gateway Pending") input[type="checkbox"]').check();
    const [upiPayRes] = await Promise.all([
      cashPage.waitForResponse((r) => r.url().includes("/api/v1/billing/payments") && r.request().method() === "POST"),
      cashPage.click('button:has-text("Record Payment")'),
    ]);
    assert(upiPayRes.ok(), `Expected pending UPI payment POST to succeed, got ${upiPayRes.status()}`);
    await cashPage.waitForSelector('button:has-text("Confirm Webhook")', { timeout: 10000 });
    await cashPage.click('button:has-text("Confirm Webhook")');
    await cashPage.waitForSelector("text=Webhook payment confirmed.", { timeout: 10000 });
    await cashPage.screenshot({ path: path.join(ARTIFACTS_DIR, "09-billing-payment-collected.png"), fullPage: true });

    // 7c. Verify Invoice PDF & Receipt PDF return %PDF-
    const pdfChecks = await cashPage.evaluate(async ({ invoiceId, paymentId }) => {
      const invPdf = await fetch(`/api/v1/billing/invoices/${invoiceId}/pdf`, {
        credentials: "include",
        headers: { "X-Hospital-ID": "11111111-1111-4111-8111-111111111111" },
      });
      const recPdf = await fetch(`/api/v1/billing/payments/${paymentId}/receipt-pdf`, {
        credentials: "include",
        headers: { "X-Hospital-ID": "11111111-1111-4111-8111-111111111111" },
      });
      return {
        invStatus: invPdf.status,
        invHead: (await invPdf.text()).slice(0, 5),
        recStatus: recPdf.status,
        recHead: (await recPdf.text()).slice(0, 5),
      };
    }, { invoiceId: inv.invoice_id, paymentId: cashPaymentId });
    assert(pdfChecks.invStatus === 200 && pdfChecks.invHead === "%PDF-", `Invoice PDF failed: ${JSON.stringify(pdfChecks)}`);
    assert(pdfChecks.recStatus === 200 && pdfChecks.recHead === "%PDF-", `Receipt PDF failed: ${JSON.stringify(pdfChecks)}`);

    // 7d. 2-step Refund lifecycle (Request -> Approve -> Confirm Refund) + Close & Review Shift
    await cashPage.click('button:has-text("Cashier Shifts & Refunds")');
    const refSection = cashPage.locator('section:has(> h2:has-text("Refund Requests & Approvals"))');
    await refSection.locator('input[placeholder="Payment UUID *"]').fill(cashPaymentId);
    await refSection.locator('input[placeholder="Amount"]').fill("50.00");
    await refSection.locator('input[placeholder="Reason"]').fill("E2E partial refund verification");
    await refSection.locator('button:has-text("Request Refund")').click();
    await cashPage.waitForSelector("text=Refund requested.", { timeout: 10000 });

    // Maker-Checker: separate approver (hospital_admin) approves the refund
    const refApprCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const refApprPage = await refApprCtx.newPage();
    await loginStaff(refApprPage, "admin66@example.com", "AdminPass123!");
    await refApprPage.goto(`${FRONTEND_URL}/staff/billing`, { waitUntil: "networkidle" });
    await refApprPage.click('button:has-text("Cashier Shifts & Refunds")');
    await refApprPage.waitForSelector('button:has-text("Approve")', { timeout: 10000 });
    await refApprPage.click('button:has-text("Approve")');
    await refApprPage.waitForSelector("text=Refund approved.", { timeout: 10000 });
    await refApprCtx.close();

    await cashPage.click('button:has-text("Refresh")');
    await cashPage.waitForSelector('button:has-text("Confirm Refund")', { timeout: 10000 });
    await cashPage.click('button:has-text("Confirm Refund")');
    await cashPage.waitForSelector("text=Refund confirmed", { timeout: 10000 });
    await cashPage.screenshot({ path: path.join(ARTIFACTS_DIR, "10-billing-refund-confirmed.png"), fullPage: true });

    // 7e. Reconciliation
    await cashPage.click('button:has-text("Reconciliation & Voice")');
    await cashPage.click('button:has-text("Run Financial Reconciliation")');
    await cashPage.waitForSelector("text=Financial reconciliation completed.", { timeout: 10000 });
    await cashPage.screenshot({ path: path.join(ARTIFACTS_DIR, "11-billing-reconciliation-balanced.png"), fullPage: true });

    // 7f. Close & Review Shift
    await cashPage.click('button:has-text("Cashier Shifts & Refunds")');
    await cashPage.fill('input[placeholder="Counted Cash"]', "1050.00");
    await cashPage.fill('input[placeholder="Variance explanation"]', "Opening 1000 + 100 cash - 50 cash refund");
    await cashPage.click('button:has-text("Close Shift")');
    await cashPage.waitForSelector('button:has-text("Review & Approve Shift")', { timeout: 10000 });
    await cashPage.click('button:has-text("Review & Approve Shift")');
    await cashPage.waitForTimeout(400);

    // 7g. Mobile Billing Dashboard screenshot
    await cashPage.setViewportSize({ width: 390, height: 844 });
    await cashPage.click('button:has-text("Billing Dashboard")');
    await cashPage.screenshot({ path: path.join(ARTIFACTS_DIR, "12-mobile-billing-dashboard.png"), fullPage: true });
    await cashCtx.close();

    // 8. Patient Tracking Billing & Mobile View Verification (mandatory, never skipped!)
    await patPage.reload({ waitUntil: "networkidle" });
    await patPage.waitForSelector("text=Hospital Billing & Invoices", { timeout: 15000 });
    await patPage.waitForSelector("text=Payments & Receipts", { timeout: 10000 });
    await patPage.waitForSelector("text=50.00", { timeout: 10000 });
    const receiptHref = await patPage.locator('a:has-text("Receipt PDF")').first().getAttribute("href");
    assert(receiptHref && receiptHref.includes("/api/v1/billing/patient/payments/"), `Expected patient Receipt PDF link, got ${receiptHref}`);
    const patPdfCheck = await patPage.evaluate(async (href) => {
      const r = await fetch(href);
      return { status: r.status, head: (await r.text()).slice(0, 5) };
    }, receiptHref);
    assert(patPdfCheck.status === 200 && patPdfCheck.head === "%PDF-", `Patient Receipt PDF failed: ${JSON.stringify(patPdfCheck)}`);
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "13-patient-tracking-billing.png"), fullPage: true });
    await patPage.setViewportSize({ width: 390, height: 844 });
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "14-mobile-patient-tracking-billing.png"), fullPage: true });
    await patPage.reload({ waitUntil: "networkidle" });
    await patPage.waitForSelector("text=Hospital Billing & Invoices", { timeout: 10000 });
    await patCtx.close();

    console.log(`Phase 7.5 genuine E2E journey passed (trackingRef=${trackingRef || "N/A"}).`);
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
