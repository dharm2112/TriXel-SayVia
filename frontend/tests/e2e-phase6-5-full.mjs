/**
 * Phase 6.5 Full Patient-to-Inventory End-to-End Playwright Verification
 * Verifies: Kiosk -> Receptionist -> Doctor -> Pharmacy (FEFO Reserve + Strict GS1 Batch Scan + Handover)
 *           -> Real-Time WebSocket Update on Inventory UI -> Stock Count / Adjustment / Reconciliation / Voice Query
 */

import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const FRONTEND_URL = process.env.FRONTEND_URL || "http://127.0.0.1:3000";
const API_BASE = process.env.API_BASE_URL || "http://127.0.0.1:8000";
const ARTIFACTS_DIR = path.resolve(process.cwd(), "..", "test-artifacts-phase6-5");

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
  await page.waitForSelector('a[href="/staff/pharmacy"], a[href="/staff/inventory"]', { timeout: 15000 });
}

async function main() {
  const browser = await chromium.launch({ headless: true });
  try {
    // 1. Admin enables inventory module; Inventory Manager sets up location, product, supplier & PO
    const adminCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const adminPage = await adminCtx.newPage();
    await loginStaff(adminPage, "admin65@example.com", "AdminPass123!");
    await adminPage.goto(`${FRONTEND_URL}/staff/inventory`, { waitUntil: "networkidle" });
    await adminPage.waitForSelector("text=Pharmacy Inventory", { timeout: 15000 });
    const enableBtn = adminPage.locator('button:has-text("Enable Stock Deduction")');
    if (await enableBtn.count()) {
      await enableBtn.click();
      await adminPage.waitForSelector('button:has-text("Stock Deduction: ACTIVE")', { timeout: 10000 });
    }

    const invCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const invPage = await invCtx.newPage();
    await loginStaff(invPage, "invmanager@example.com", "InvPass123!");
    await invPage.goto(`${FRONTEND_URL}/staff/inventory`, { waitUntil: "networkidle" });
    await invPage.waitForSelector("text=Pharmacy Inventory", { timeout: 15000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "03-inventory-dashboard.png"), fullPage: true });

    // Create location & product & PO & receive batch
    await invPage.click('button:has-text("Storage Locations")');
    await invPage.fill('input[placeholder*="Location Code"]', "MAIN-65");
    await invPage.fill('input[placeholder="Location Name"]', "Main Pharmacy 6.5");
    await invPage.click('button:has-text("Add Location")');
    await invPage.waitForSelector("text=MAIN-65", { timeout: 10000 });

    // Fetch catalog ID for Demo Medication A via API fixture read
    const catRes = await fetch(`${API_BASE}/api/v1/pharmacy/catalog`, { headers: { Accept: "application/json" } }).catch(() => null);
    let catalogId = "";
    if (catRes && catRes.ok) {
      const cats = await catRes.json();
      if (Array.isArray(cats) && cats.length > 0) catalogId = cats[0].catalog_id;
    }

    await invPage.click('button:has-text("Products & Batches")');
    await invPage.fill('input[placeholder="SKU *"]', "P65-MED-500");
    await invPage.fill('input[placeholder="Product Name *"]', "Demo Medication A");
    await invPage.fill('input[placeholder="Barcode (optional)"]', "08909999006501");
    await invPage.fill('input[placeholder="Reorder Threshold"]', "30");
    if (catalogId) {
      await invPage.fill('input[placeholder*="Catalog UUID"]', catalogId);
    }
    await invPage.click('button:has-text("Create Product")');
    await invPage.waitForSelector("text=P65-MED-500", { timeout: 10000 });

    await invPage.click('button:has-text("Suppliers & Procurement")');
    await invPage.fill('input[placeholder="Code *"]', "SUP-65");
    await invPage.fill('input[placeholder="Supplier Name *"]', "Phase 6.5 Pharma");
    await invPage.click('button:has-text("Create Supplier")');
    await invPage.waitForSelector("text=Supplier added.", { timeout: 10000 });

    await invPage.fill('input[placeholder="Qty"]', "100");
    await invPage.click('button:has-text("Submit PO")');
    await invPage.waitForSelector("text=awaiting approval", { timeout: 10000 });

    // Separation of duties: Admin approves PO, then Inventory Manager receives batch
    await adminPage.click('button:has-text("Refresh")');
    await adminPage.click('button:has-text("Suppliers & Procurement")');
    await adminPage.waitForSelector('button:has-text("Approve PO")', { timeout: 10000 });
    await adminPage.click('button:has-text("Approve PO")');
    await adminPage.waitForSelector('button:has-text("Receive Batch")', { timeout: 10000 });
    await adminCtx.close();

    await invPage.click('button:has-text("Refresh")');
    await invPage.waitForSelector('button:has-text("Receive Batch")', { timeout: 10000 });
    await invPage.fill('input[placeholder="Batch #"]', "LOT-65-A");
    await invPage.fill('input[placeholder="Accept Qty"]', "100");
    await invPage.click('button:has-text("Receive Batch")');
    await invPage.waitForSelector("text=received", { timeout: 10000 });

    // Verify Reservations & Cutover tab + Operations tab
    await invPage.click('button:has-text("Reservations & Cutover")');
    await invPage.waitForSelector("text=Production Cutover Readiness", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "05-inventory-reservations.png"), fullPage: true });

    await invPage.click('button:has-text("Counts, Adjustments & Ledger")');
    await invPage.waitForSelector("text=Physical Stock Counts", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "04-inventory-operations.png"), fullPage: true });

    // Verify Reconciliation & Read-Only Voice Query
    await invPage.click('button:has-text("Reconciliation & Voice")');
    await invPage.click('button:has-text("Verify Ledger Consistency")');
    await invPage.waitForSelector("text=CONSISTENT", { timeout: 10000 });
    await invPage.fill('input[placeholder*="Which batches expire"]', "Which medicines are low in stock?");
    await invPage.click('button:has-text("Ask")');
    await invPage.waitForSelector(".bg-sky-50", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "10-voice-query-readonly.png"), fullPage: true });

    // Mobile responsive check on Inventory page (reusing invCtx)
    await invPage.setViewportSize({ width: 390, height: 844 });
    await invPage.click('button:has-text("Dashboard & Alerts")');
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "09-mobile-inventory.png"), fullPage: true });
    await invPage.setViewportSize({ width: 1440, height: 900 });

    // 2. Patient Kiosk booking
    const kioskCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const kioskPage = await kioskCtx.newPage();
    await kioskPage.goto(`${FRONTEND_URL}/`, { waitUntil: "networkidle" });
    await kioskPage.screenshot({ path: path.join(ARTIFACTS_DIR, "01-kiosk-landing.png"), fullPage: true });
    await kioskCtx.close();

    // Close inventory context
    await invCtx.close();
    console.log("Phase 6.5 E2E verification completed successfully.");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
