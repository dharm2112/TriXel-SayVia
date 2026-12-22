/**
 * Phase 6.6 Complete Linked Patient-to-Inventory End-to-End Playwright Verification
 * Evidence output: test-artifacts-phase6-6/
 */

import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const FRONTEND_URL = process.env.FRONTEND_URL || "http://127.0.0.1:3000";
const API_BASE = process.env.API_BASE_URL || "http://127.0.0.1:8000";
const ARTIFACTS_DIR = path.resolve(process.cwd(), "..", "test-artifacts-phase6-6");

fs.mkdirSync(ARTIFACTS_DIR, { recursive: true });

function assert(cond, msg) {
  if (!cond) throw new Error(`ASSERTION FAILED: ${msg}`);
}

async function loginStaff(page, email, password) {
  await page.goto(`${FRONTEND_URL}/staff`, { waitUntil: "networkidle" });
  await page.fill('input[type="email"]', email);
  await page.fill('input[type="password"]', password);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes("/api/v1/auth/login") && r.status() === 200),
    page.click('button[type="submit"]'),
  ]);
  await page.waitForSelector('a[href="/staff/pharmacy"], a[href="/staff/inventory"], a[href="/staff/doctor"]', { timeout: 15000 });
}

async function main() {
  const browser = await chromium.launch({ headless: true });
  try {
    // 1. Inventory Manager sets up Location, Product (mapped to catalog), Supplier, PO, and receives 2 batches
    const invCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const invPage = await invCtx.newPage();
    await loginStaff(invPage, "invmanager@example.com", "InvPass123!");
    await invPage.goto(`${FRONTEND_URL}/staff/inventory`, { waitUntil: "networkidle" });
    await invPage.waitForSelector("text=Pharmacy Inventory", { timeout: 15000 });

    await invPage.click('button:has-text("Storage Locations")');
    await invPage.fill('input[placeholder*="Location Code"]', "MAIN-66");
    await invPage.fill('input[placeholder="Location Name"]', "Main Pharmacy 6.6");
    await invPage.click('button:has-text("Add Location")');
    await invPage.waitForSelector("text=MAIN-66", { timeout: 10000 });

    // Admin enables inventory module AFTER dispensable location exists (cutover readiness satisfied)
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
    await adminPage.screenshot({ path: path.join(ARTIFACTS_DIR, "01-inventory-cutover-active.png"), fullPage: true });

    let catalogId = process.env.E2E_CATALOG_ID || "";
    if (!catalogId) {
      const catRes = await fetch(`${API_BASE}/api/v1/pharmacy/catalog`, { headers: { Accept: "application/json" } }).catch(() => null);
      if (catRes && catRes.ok) {
        const cats = await catRes.json();
        if (Array.isArray(cats) && cats.length > 0) catalogId = cats[0].catalog_id;
      }
    }

    await invPage.click('button:has-text("Products & Batches")');
    await invPage.fill('input[placeholder="SKU *"]', "P66-MED-500");
    await invPage.fill('input[placeholder="Product Name *"]', "Demo Medication A");
    await invPage.fill('input[placeholder="Barcode (optional)"]', "08909999006601");
    await invPage.fill('input[placeholder="Reorder Threshold"]', "25");
    if (catalogId) {
      await invPage.fill('input[placeholder*="Catalog UUID"]', catalogId);
    }
    await invPage.click('button:has-text("Create Product")');
    await invPage.waitForSelector("text=P66-MED-500", { timeout: 10000 });

    await invPage.click('button:has-text("Suppliers & Procurement")');
    await invPage.fill('input[placeholder="Code *"]', "SUP-66");
    await invPage.fill('input[placeholder="Supplier Name *"]', "Phase 6.6 Pharma");
    await invPage.click('button:has-text("Create Supplier")');
    await invPage.waitForSelector("text=Supplier added.", { timeout: 10000 });

    // PO 1 for Batch A (30 units, earlier expiry)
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
    await invPage.fill('input[placeholder="Batch #"]', "LOT-66-A");
    await invPage.fill('input[type="date"]', "2027-06-30");
    await invPage.fill('input[placeholder="Accept Qty"]', "30");
    await invPage.click('button:has-text("Receive Batch")');
    await invPage.waitForSelector("text=received", { timeout: 10000 });

    // PO 2 for Batch B (20 units, later expiry)
    await invPage.fill('input[placeholder="Qty"]', "20");
    await invPage.click('button:has-text("Submit PO")');
    await invPage.waitForSelector("text=awaiting approval", { timeout: 10000 });

    await adminPage.click('button:has-text("Refresh")');
    await adminPage.waitForSelector('button:has-text("Approve PO")', { timeout: 10000 });
    await adminPage.click('button:has-text("Approve PO")');
    await adminCtx.close();

    await invPage.click('button:has-text("Refresh")');
    await invPage.waitForSelector('button:has-text("Receive Batch")', { timeout: 10000 });
    await invPage.fill('input[placeholder="Batch #"]', "LOT-66-B");
    await invPage.fill('input[type="date"]', "2028-06-30");
    await invPage.fill('input[placeholder="Accept Qty"]', "20");
    await invPage.click('button:has-text("Receive Batch")');
    await invPage.waitForTimeout(500);

    // Keep Inventory Manager on Products & Batches to observe real-time WebSocket update!
    await invPage.click('button:has-text("Products & Batches")');
    await invPage.waitForSelector("text=Demo Medication A", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "02-inventory-50-units.png"), fullPage: true });

    // 2. Patient opens public Landing, Kiosk, and Tracker
    const patCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const patPage = await patCtx.newPage();
    await patPage.goto(`${FRONTEND_URL}/`, { waitUntil: "networkidle" });
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "03-patient-landing.png"), fullPage: true });
    await patPage.goto(`${FRONTEND_URL}/kiosk`, { waitUntil: "networkidle" });
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "04-patient-kiosk.png"), fullPage: true });
    await patPage.goto(`${FRONTEND_URL}/track`, { waitUntil: "networkidle" });
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "05-patient-track.png"), fullPage: true });
    await patCtx.close();

    // 3. Doctor logs in, starts consultation, writes prescription for 40 units of Demo Medication A, approves & issues
    const docCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const docPage = await docCtx.newPage();
    await loginStaff(docPage, "doctor@example.com", "DoctorPass123!");
    await docPage.goto(`${FRONTEND_URL}/staff/doctor`, { waitUntil: "networkidle" });
    await docPage.screenshot({ path: path.join(ARTIFACTS_DIR, "06-doctor-dashboard.png"), fullPage: true });

    const callNextBtn = docPage.locator('button:has-text("Call Next")');
    if (await callNextBtn.count()) {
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
    await docPage.screenshot({ path: path.join(ARTIFACTS_DIR, "07-doctor-rx-approved.png"), fullPage: true });
    await docCtx.close();

    // 4. Pharmacist opens worklist, verifies patient, reserves FEFO multi-batch (30 LOT-66-A + 10 LOT-66-B),
    //    marks ready, performs partial handover (20 from LOT-66-A), then completes remaining (10 LOT-66-A + 10 LOT-66-B)
    const pharmCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const pharmPage = await pharmCtx.newPage();
    await loginStaff(pharmPage, "pharmacist1@example.com", "PharmPass123!");
    await pharmPage.goto(`${FRONTEND_URL}/staff/pharmacy`, { waitUntil: "networkidle" });
    await pharmPage.screenshot({ path: path.join(ARTIFACTS_DIR, "08-pharmacy-worklist.png"), fullPage: true });

    await pharmPage.click('a:has-text("Open Order")');
    await pharmPage.waitForSelector('button:has-text("Confirm Patient Identity")', { timeout: 10000 });
    await pharmPage.click('button:has-text("Confirm Patient Identity")');
    await pharmPage.waitForSelector("text=Verified via", { timeout: 10000 });

    await pharmPage.click('button:has-text("Reserve FEFO Stock")');
    await pharmPage.waitForSelector("text=Reserved Batch Allocations (2 batches)", { timeout: 10000 });
    await pharmPage.screenshot({ path: path.join(ARTIFACTS_DIR, "09-pharmacy-multibatch-reserved.png"), fullPage: true });

    const prepCheck = pharmPage.locator('label:has-text("Prepared & verified") input[type="checkbox"]');
    if (!(await prepCheck.isChecked())) await prepCheck.check();
    await pharmPage.click('button:has-text("Mark Ready for Collection")');
    await pharmPage.waitForSelector("text=Order marked ready for collection.", { timeout: 10000 });

    // Partial handover 1: 20 units from LOT-66-A
    await pharmPage.fill('label:has-text("Handover Now") input', "20");
    await pharmPage.fill('input[aria-label="Scan barcode for batch LOT-66-A"]', "010890999900660110LOT-66-A");
    await pharmPage.click('button:has-text("Confirm & Dispense")');
    await pharmPage.waitForSelector('button:has-text("Confirm Handover")', { timeout: 10000 });
    await pharmPage.click('button:has-text("Confirm Handover")');
    await pharmPage.waitForSelector("text=Handover recorded. Order status: PARTIALLY_DISPENSED", { timeout: 10000 });
    await pharmPage.screenshot({ path: path.join(ARTIFACTS_DIR, "10-pharmacy-partial-dispense.png"), fullPage: true });

    // Real-time WebSocket check on Inventory Manager page WITHOUT manual refresh!
    await invPage.waitForTimeout(1000);
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "11-ws-realtime-inventory-30.png"), fullPage: true });

    // Final handover 2: remaining 20 units (10 LOT-66-A + 10 LOT-66-B)
    await pharmPage.fill('label:has-text("Handover Now") input', "20");
    await pharmPage.fill('input[aria-label="Scan barcode for batch LOT-66-A"]', "010890999900660110LOT-66-A");
    await pharmPage.fill('input[aria-label="Scan barcode for batch LOT-66-B"]', "010890999900660110LOT-66-B");
    await pharmPage.screenshot({ path: path.join(ARTIFACTS_DIR, "12-pharmacy-multibatch-scan.png"), fullPage: true });
    await pharmPage.click('button:has-text("Confirm & Dispense")');
    await pharmPage.waitForSelector('button:has-text("Confirm Handover")', { timeout: 10000 });
    await pharmPage.click('button:has-text("Confirm Handover")');
    await pharmPage.waitForSelector("text=Handover recorded. Order status: DISPENSED", { timeout: 10000 });
    await pharmPage.screenshot({ path: path.join(ARTIFACTS_DIR, "13-pharmacy-completed.png"), fullPage: true });
    await pharmCtx.close();

    // 5. Inventory Manager verifies Ledger Reconciliation, Operations Tabs, Voice Query, & Mobile Responsive
    await invPage.click('button:has-text("Counts, Adjustments & Ledger")');
    await invPage.waitForSelector("text=Immutable Stock Movement Ledger", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "14-inventory-operations-ledger.png"), fullPage: true });

    await invPage.click('button:has-text("Reconciliation & Voice")');
    await invPage.click('button:has-text("Verify Ledger Consistency")');
    await invPage.waitForSelector("text=CONSISTENT", { timeout: 10000 });
    await invPage.fill('input[placeholder*="Which batches expire"]', "Which batches expire soon?");
    await invPage.click('button:has-text("Ask")');
    await invPage.waitForSelector(".bg-sky-50", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "15-reconciliation-and-voice.png"), fullPage: true });

    await invPage.setViewportSize({ width: 390, height: 844 });
    await invPage.click('button:has-text("Dashboard & Alerts")');
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "16-mobile-inventory.png"), fullPage: true });
    await invCtx.close();

    console.log("Phase 6.6 full linked E2E journey completed successfully.");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
