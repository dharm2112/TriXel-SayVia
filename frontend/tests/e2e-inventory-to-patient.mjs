import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const FRONTEND_URL = "http://127.0.0.1:3000";
const ARTIFACTS_DIR = path.resolve("..", "test-artifacts-phase6");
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

async function loginStaff(page, email, password) {
  await page.goto(`${FRONTEND_URL}/staff`, { waitUntil: "networkidle" });
  await page.fill('input[type="email"]', email);
  await page.fill('input[type="password"]', password);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes("/api/v1/auth/login") && r.status() === 200),
    page.click('button[type="submit"]'),
  ]);
  await page.waitForTimeout(400);
}

async function main() {
  const executablePath = findChromeExecutable();
  const browser = await chromium.launch({
    headless: true,
    ...(executablePath ? { executablePath } : {}),
  });

  const invCtx = await browser.newContext({ viewport: { width: 1366, height: 900 } });
  const adminCtx = await browser.newContext({ viewport: { width: 1366, height: 900 } });
  const docCtx = await browser.newContext({ viewport: { width: 1366, height: 900 } });
  const pharmCtx = await browser.newContext({ viewport: { width: 1366, height: 900 } });
  const pharm2Ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const mobileCtx = await browser.newContext({ viewport: { width: 390, height: 844 } });

  const catalogId = process.env.E2E_CATALOG_ID || "";

  try {
    // 1. Inventory Manager logs in, creates location, product (linked to catalog), supplier, and PO
    const invPage = await invCtx.newPage();
    await loginStaff(invPage, "invmanager@example.com", "InvPass123!");
    await invPage.goto(`${FRONTEND_URL}/staff/inventory`, { waitUntil: "domcontentloaded" });
    await invPage.waitForSelector("text=Pharmacy Inventory & Batch Control", { timeout: 15000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "01-inventory-dashboard.png"), fullPage: true });

    // Storage location
    await invPage.click('button:has-text("Storage Locations")');
    await invPage.fill('input[placeholder*="Location Code"]', "MAIN-PHARM");
    await invPage.fill('input[placeholder="Location Name"]', "Main Pharmacy Store");
    await invPage.click('button:has-text("Add Location")');
    await invPage.waitForSelector("text=MAIN-PHARM", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "05-storage-locations.png"), fullPage: true });

    // Product
    await invPage.click('button:has-text("Products & Batches")');
    await invPage.fill('input[placeholder="SKU *"]', "DM-A-500");
    await invPage.fill('input[placeholder="Product Name *"]', "Demo Medication A");
    await invPage.fill('input[placeholder="Barcode (optional)"]', "08909999000111");
    await invPage.fill('input[placeholder="Reorder Threshold"]', "60");
    if (catalogId) {
      await invPage.fill('input[placeholder*="Catalog UUID"]', catalogId);
    }
    await invPage.click('button:has-text("Create Product")');
    await invPage.waitForSelector("text=DM-A-500", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "02-product-catalog.png"), fullPage: true });

    // Supplier & PO
    await invPage.click('button:has-text("Suppliers & Procurement")');
    await invPage.fill('input[placeholder="Code *"]', "SUP-01");
    await invPage.fill('input[placeholder="Supplier Name *"]', "Synthetic Pharma Co");
    await invPage.click('button:has-text("Create Supplier")');
    await invPage.waitForSelector("text=Supplier added.", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "06-supplier-management.png"), fullPage: true });

    const poSelects = invPage.locator('form:has-text("Create Purchase Order") select');
    await poSelects.nth(0).selectOption({ label: "Synthetic Pharma Co" });
    await poSelects.nth(1).selectOption({ label: "Demo Medication A" });
    await invPage.click('button:has-text("Submit PO")');
    await invPage.waitForSelector("text=/awaiting approval/i", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "07-purchase-order.png"), fullPage: true });

    // 2. Hospital Admin enables stock deduction & approves PO
    const admPage = await adminCtx.newPage();
    await loginStaff(admPage, "admin@example.com", "AdminPass123!");
    await admPage.goto(`${FRONTEND_URL}/staff/inventory`, { waitUntil: "domcontentloaded" });
    await admPage.waitForSelector("text=Pharmacy Inventory & Batch Control", { timeout: 15000 });
    const enableBtn = admPage.locator('button:has-text("Enable Stock Deduction")');
    if (await enableBtn.isVisible().catch(() => false)) {
      await enableBtn.click();
      await admPage.waitForSelector("text=Stock Deduction: ACTIVE", { timeout: 10000 });
    }
    await admPage.click('button:has-text("Suppliers & Procurement")');
    await admPage.click('button:has-text("Approve PO")');
    await admPage.waitForSelector("text=/approved/i", { timeout: 10000 });

    // 3. Inventory Manager receives Batch A (40 units, earlier) and Batch B (60 units, later)
    await invPage.reload({ waitUntil: "domcontentloaded" });
    await invPage.click('button:has-text("Suppliers & Procurement")');
    await invPage.fill('input[placeholder="Batch #"]', "BATCH-A");
    await invPage.fill('input[type="date"]', "2027-06-30");
    await invPage.fill('input[placeholder="Accept Qty"]', "40");
    await invPage.click('button:has-text("Receive Batch")');
    await invPage.waitForSelector("text=/partially received/i", { timeout: 10000 });

    await invPage.fill('input[placeholder="Batch #"]', "BATCH-B");
    await invPage.fill('input[type="date"]', "2028-06-30");
    await invPage.fill('input[placeholder="Accept Qty"]', "60");
    await invPage.click('button:has-text("Receive Batch")');
    await invPage.waitForSelector("text=/fully received/i", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "08-goods-receipt.png"), fullPage: true });

    await invPage.click('button:has-text("Products & Batches")');
    await invPage.waitForSelector("text=100.0000", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "09-stock-balance.png"), fullPage: true });

    // Product detail page check
    await invPage.click('a:has-text("Details")');
    await invPage.waitForSelector("text=Batch & Location Balances (FEFO Order)", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "03-product-details.png"), fullPage: true });

    // 4. Doctor logs in, starts consultation, approves prescription for 50 units of Demo Medication A
    const dPage = await docCtx.newPage();
    await loginStaff(dPage, "doctor@example.com", "DoctorPass123!");
    await dPage.goto(`${FRONTEND_URL}/staff/doctor`, { waitUntil: "domcontentloaded" });
    await dPage.waitForSelector("text=Doctor Schedule & Live Queue", { timeout: 15000 });

    const startBtn = dPage.locator('button:has-text("Start Consultation"), a:has-text("Resume Consultation")').first();
    if (!(await startBtn.isVisible().catch(() => false))) {
      const callNextBtn = dPage.locator('button:has-text("Call Next")').first();
      if (await callNextBtn.isVisible().catch(() => false)) {
        await callNextBtn.click();
      }
    }
    await startBtn.waitFor({ state: "visible", timeout: 15000 });
    await startBtn.click();
    await dPage.waitForURL(/\/staff\/doctor\/consultation\//, { timeout: 15000 });

    await dPage.fill('input[placeholder="Search hospital medication catalog…"]', "Demo Medication A");
    await dPage.click('button:has-text("Demo Medication A")');
    await dPage.fill('input[placeholder="Supply Qty (e.g. 10)"]', "50");
    await dPage.fill('input[placeholder="Qty Unit (tablets)"]', "tablets");
    await dPage.click('button:has-text("Save Rx Draft")');
    await dPage.waitForSelector('button:has-text("Review & Approve Rx")', { timeout: 15000 });
    await dPage.click('button:has-text("Review & Approve Rx")');
    await dPage.waitForSelector('button:has-text("Approve & Issue Prescription")', { timeout: 15000 });
    const ackCheckbox = dPage.locator('label:has-text("I have reviewed and acknowledge the clinical warnings above") input[type="checkbox"]');
    if (await ackCheckbox.isVisible().catch(() => false)) {
      await ackCheckbox.check();
    }
    await dPage.click('button:has-text("Approve & Issue Prescription")');
    await dPage.waitForSelector("text=Status: APPROVED", { timeout: 15000 });

    // 5. Pharmacist 1 opens order, verifies patient, reserves FEFO stock, prepares, partial dispenses 30
    const pPage = await pharmCtx.newPage();
    await loginStaff(pPage, "pharmacist1@example.com", "PharmPass123!");
    await pPage.goto(`${FRONTEND_URL}/staff/pharmacy`, { waitUntil: "domcontentloaded" });
    await pPage.waitForSelector("text=Pharmacy Worklist & Dispensing", { timeout: 15000 });
    await pPage.click('a:has-text("Open Order")');
    await pPage.waitForURL(/\/staff\/pharmacy\/orders\//, { timeout: 15000 });

    await pPage.click('button:has-text("Confirm Patient Identity")');
    await pPage.waitForSelector("text=Verified via", { timeout: 10000 });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "12-pharmacy-stock-availability.png"), fullPage: true });

    await pPage.click('button:has-text("Reserve FEFO Stock")');
    await pPage.waitForSelector("text=FEFO inventory stock reserved for this order.", { timeout: 10000 });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "14-reservation.png"), fullPage: true });

    const prepInput = pPage.locator('label:has-text("Preparing") input');
    await prepInput.fill("50");
    const prepCheckboxes = pPage.locator('label:has-text("Prepared & verified") input[type="checkbox"]');
    const prepCount = await prepCheckboxes.count();
    for (let i = 0; i < prepCount; i += 1) {
      await prepCheckboxes.nth(i).check();
    }
    await pPage.click('button:has-text("Mark Ready for Collection")');
    await pPage.waitForSelector("text=Order marked ready for collection.", { timeout: 10000 });

    const handoverInput = pPage.locator('label:has-text("Handover Now") input');
    await handoverInput.fill("30");
    await pPage.fill('label:has-text("Scan Barcode") input', "010890999900011110BATCH-A");
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "15-barcode-verification.png"), fullPage: true });
    await pPage.click('button:has-text("Confirm & Dispense")');
    await pPage.waitForSelector('button:has-text("Confirm Handover")', { timeout: 10000 });
    await pPage.click('button:has-text("Confirm Handover")');
    await pPage.waitForSelector("text=PARTIALLY_DISPENSED", { timeout: 15000 });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "16-partial-dispensing.png"), fullPage: true });

    const orderUrl = pPage.url();

    // 6. Second pharmacist completes remaining 20
    const p2Page = await pharm2Ctx.newPage();
    await loginStaff(p2Page, "pharmacist2@example.com", "PharmPass123!");
    await p2Page.goto(orderUrl, { waitUntil: "domcontentloaded" });
    await p2Page.waitForSelector("text=/partially dispensed/i", { timeout: 15000 });
    const handover2 = p2Page.locator('label:has-text("Handover Now") input');
    await handover2.fill("20");
    await p2Page.click('button:has-text("Confirm & Dispense")');
    await p2Page.waitForSelector('button:has-text("Confirm Handover")', { timeout: 10000 });
    await p2Page.click('button:has-text("Confirm Handover")');
    await p2Page.waitForSelector("text=/Handover recorded/i", { timeout: 15000 });
    await p2Page.screenshot({ path: path.join(ARTIFACTS_DIR, "17-complete-dispensing.png"), fullPage: true });

    // 7. Inventory Manager verifies 50 remaining, low-stock alert, reconciliation & voice query
    await invPage.goto(`${FRONTEND_URL}/staff/inventory`, { waitUntil: "domcontentloaded" });
    await invPage.waitForSelector("text=Active Low-Stock & Expiry Alerts", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "11-low-stock-alert.png"), fullPage: true });

    await invPage.click('button:has-text("Reconciliation & Voice")');
    await invPage.click('button:has-text("Verify Ledger Consistency")');
    await invPage.waitForSelector("text=CONSISTENT (0 discrepancies)", { timeout: 10000 });
    await invPage.fill('input[placeholder*="Ask:"]', "Which medicines are low in stock?");
    await invPage.click('button:has-text("Ask")');
    await invPage.waitForSelector("text=Demo Medication A", { timeout: 10000 });
    await invPage.screenshot({ path: path.join(ARTIFACTS_DIR, "26-full-workflow-completed.png"), fullPage: true });

    // 8. Mobile viewport check
    const mPage = await invCtx.newPage();
    await mPage.setViewportSize({ width: 390, height: 844 });
    await mPage.goto(`${FRONTEND_URL}/staff/inventory`, { waitUntil: "domcontentloaded" });
    await mPage.waitForSelector("text=Pharmacy Inventory & Batch Control", { timeout: 15000 });
    await mPage.screenshot({ path: path.join(ARTIFACTS_DIR, "25-mobile-inventory.png"), fullPage: true });
    await mobileCtx.close().catch(() => {});

    console.log("PHASE_6_INVENTORY_E2E_SUCCESS");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error("PHASE_6_INVENTORY_E2E_FAILED", err);
  process.exit(1);
});
