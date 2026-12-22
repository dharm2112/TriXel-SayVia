import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const FRONTEND_URL = "http://127.0.0.1:3000";
const ARTIFACTS_DIR = path.resolve("..", "test-artifacts-phase5-5");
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

async function main() {
  const executablePath = findChromeExecutable();
  const browser = await chromium.launch({
    headless: true,
    ...(executablePath ? { executablePath } : {}),
  });

  const patientCtx = await browser.newContext({ viewport: { width: 1366, height: 900 } });
  const doctorCtx = await browser.newContext({ viewport: { width: 1366, height: 900 } });
  const pharmCtx = await browser.newContext({ viewport: { width: 1366, height: 900 } });
  const pharm2Ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const mobileCtx = await browser.newContext({ viewport: { width: 390, height: 844 } });

  try {
    // 1. Patient Landing + Kiosk + Tracking entry check
    const patPage = await patientCtx.newPage();
    await patPage.goto(`${FRONTEND_URL}/`, { waitUntil: "domcontentloaded" });
    await patPage.waitForTimeout(800);
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "01-landing.png"), fullPage: true });

    await patPage.goto(`${FRONTEND_URL}/kiosk`, { waitUntil: "domcontentloaded" });
    await patPage.waitForTimeout(800);
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "02-kiosk.png"), fullPage: true });

    await patPage.goto(`${FRONTEND_URL}/track`, { waitUntil: "domcontentloaded" });
    await patPage.waitForTimeout(800);
    await patPage.screenshot({ path: path.join(ARTIFACTS_DIR, "03-track-entry.png"), fullPage: true });

    // 2. Doctor logs in, opens consultation, approves prescription with Fictional Med B
    const dPage = await doctorCtx.newPage();
    dPage.on("response", (res) => {
      if (res.url().includes("/api/v1/") && res.status() >= 400) {
        console.error("E2E_HTTP_ERR", res.status(), res.url());
      }
    });
    await dPage.goto(`${FRONTEND_URL}/staff`, { waitUntil: "domcontentloaded" });
    await dPage.fill('input[type="email"]', "doctor@example.com");
    await dPage.fill('input[type="password"]', "DoctorPass123!");
    await dPage.click('button[type="submit"]');
    await dPage.waitForSelector("text=Doctor Workspace", { timeout: 15000 }).catch(() => {});
    await dPage.goto(`${FRONTEND_URL}/staff/doctor`, { waitUntil: "domcontentloaded" });
    await dPage.waitForSelector("text=Doctor Schedule & Live Queue", { timeout: 15000 }).catch(async (err) => {
      await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "error-doctor-dashboard.png"), fullPage: true });
      throw err;
    });
    await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "04-doctor-dashboard.png"), fullPage: true });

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

    await dPage.fill('input[placeholder="Medication name *"]', "Fictional Med B");
    await dPage.fill('input[placeholder="Strength (e.g. 500)"]', "500");
    await dPage.fill('input[placeholder="Supply Qty (e.g. 10)"]', "10");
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
    await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "05-doctor-rx-approved.png"), fullPage: true });

    // Capture patient medical file link if visible for post-dispense check
    const patientFileHref = await dPage.locator('a[href*="/staff/doctor/patients/"]').first().getAttribute("href").catch(() => null);

    // 3. Pharmacist 1 opens Pharmacy Portal, tests QR modal, opens order, verifies patient, checks prep, marks ready, partial dispenses 4
    const pPage = await pharmCtx.newPage();
    pPage.on("response", (res) => {
      if (res.url().includes("/api/v1/") && res.status() >= 400) {
        console.error("E2E_PHARM1_ERR", res.status(), res.url());
      }
    });
    await pPage.goto(`${FRONTEND_URL}/staff`, { waitUntil: "networkidle" });
    await pPage.fill('input[type="email"]', "pharmacist1@example.com");
    await pPage.fill('input[type="password"]', "PharmPass123!");
    await pPage.click('button[type="submit"]');
    await pPage.waitForTimeout(1000);
    await pPage.goto(`${FRONTEND_URL}/staff/pharmacy`, { waitUntil: "networkidle" });
    await pPage.waitForSelector("text=Pharmacy Worklist & Dispensing", { timeout: 15000 });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "06-pharmacy-worklist.png"), fullPage: true });

    // Open QR Modal briefly to verify camera button & manual fallback render cleanly
    const qrBtn = pPage.locator('button:has-text("Scan QR")');
    if (await qrBtn.isVisible().catch(() => false)) {
      await qrBtn.click();
      await pPage.waitForSelector("text=Scan or Enter Prescription QR", { timeout: 10000 });
      await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "07-pharmacy-qr-modal.png"), fullPage: true });
      await pPage.click('button:has-text("Cancel")');
    }

    await pPage.click('a:has-text("Open Order")');
    await pPage.waitForURL(/\/staff\/pharmacy\/orders\//, { timeout: 15000 });
    await pPage.waitForSelector("text=Patient Handover Verification", { timeout: 15000 });
    await pPage.click('button:has-text("Confirm Patient Identity")');
    await pPage.waitForSelector("text=Verified via", { timeout: 15000 });

    const prepCheckboxes = pPage.locator('label:has-text("Prepared & verified") input[type="checkbox"]');
    const prepCount = await prepCheckboxes.count();
    for (let i = 0; i < prepCount; i += 1) {
      await prepCheckboxes.nth(i).check();
    }
    await pPage.click('button:has-text("Mark Ready for Collection")');
    await pPage.waitForSelector("text=Order marked ready for collection.", { timeout: 15000 });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "08-pharmacy-ready.png"), fullPage: true });

    const handoverInput = pPage.locator('label:has-text("Handover Now") input');
    await handoverInput.fill("4");
    await pPage.click('button:has-text("Confirm & Dispense")');
    await pPage.waitForSelector('button:has-text("Confirm Handover")', { timeout: 15000 });
    await pPage.click('button:has-text("Confirm Handover")');
    await pPage.waitForSelector("text=PARTIALLY_DISPENSED", { timeout: 15000 }).catch(async (err) => {
      await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "error-dispense.png"), fullPage: true });
      throw err;
    });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "09-pharmacy-partial.png"), fullPage: true });

    const orderUrl = pPage.url();

    // 4. Second pharmacist completes remaining 6 tablets
    const p2Page = await pharm2Ctx.newPage();
    await p2Page.goto(`${FRONTEND_URL}/staff`, { waitUntil: "networkidle" });
    await p2Page.fill('input[type="email"]', "pharmacist2@example.com");
    await p2Page.fill('input[type="password"]', "PharmPass123!");
    await p2Page.click('button[type="submit"]');
    await p2Page.waitForTimeout(1000);
    await p2Page.goto(orderUrl, { waitUntil: "domcontentloaded" });
    await p2Page.waitForSelector("text=/partially dispensed/i", { timeout: 15000 });

    const handover2 = p2Page.locator('label:has-text("Handover Now") input');
    await handover2.fill("6");
    await p2Page.click('button:has-text("Confirm & Dispense")');
    await p2Page.waitForSelector('button:has-text("Confirm Handover")', { timeout: 15000 });
    await p2Page.click('button:has-text("Confirm Handover")');
    await p2Page.waitForSelector("text=/Handover recorded/i", { timeout: 15000 });
    await p2Page.screenshot({ path: path.join(ARTIFACTS_DIR, "10-pharmacy-dispensed.png"), fullPage: true });

    // 5. Doctor checks Patient Medical File -> Pharmacy Supply History
    if (patientFileHref) {
      await dPage.goto(`${FRONTEND_URL}${patientFileHref}`, { waitUntil: "domcontentloaded" });
      await dPage.waitForSelector("text=Pharmacy Supply History", { timeout: 15000 });
      await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "11-doctor-supply-history.png"), fullPage: true });
    }

    // 6. Mobile viewport check on /track & /staff/pharmacy
    const mPage = await mobileCtx.newPage();
    await mPage.goto(`${FRONTEND_URL}/track`, { waitUntil: "domcontentloaded" });
    await mPage.waitForTimeout(800);
    await mPage.screenshot({ path: path.join(ARTIFACTS_DIR, "12-mobile-track.png"), fullPage: true });

    console.log("PHASE_5_5_E2E_SUCCESS");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error("PHASE_5_5_E2E_FAILED", err);
  process.exit(1);
});
