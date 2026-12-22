import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const FRONTEND_URL = "http://127.0.0.1:3000";
const ARTIFACTS_DIR = path.resolve("..", "test-artifacts-phase5");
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

  const doctorCtx = await browser.newContext({ viewport: { width: 1366, height: 900 } });
  const pharmCtx = await browser.newContext({ viewport: { width: 1366, height: 900 } });
  const pharm2Ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const mobileCtx = await browser.newContext({ viewport: { width: 390, height: 844 } });

  try {
    // 1. Doctor logs in, starts consultation, creates & approves prescription with supply quantity
    const dPage = await doctorCtx.newPage();
    await dPage.goto(`${FRONTEND_URL}/staff`, { waitUntil: "networkidle" });
    await dPage.fill('input[type="email"]', "doctor@example.com");
    await dPage.fill('input[type="password"]', "DoctorPass123!");
    await dPage.click('button[type="submit"]');
    await dPage.waitForTimeout(1000);
    await dPage.goto(`${FRONTEND_URL}/staff/doctor`, { waitUntil: "networkidle" });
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

    // Fill manual prescription with Fictional Med B, strength 500 mg, frequency BD, duration 5, quantity 10 tablets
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

    // 2. Pharmacist 1 opens Pharmacy Portal, scans/opens order, verifies patient, prepares, partial-dispenses 4
    const pPage = await pharmCtx.newPage();
    await pPage.goto(`${FRONTEND_URL}/staff`, { waitUntil: "networkidle" });
    await pPage.fill('input[type="email"]', "pharmacist1@example.com");
    await pPage.fill('input[type="password"]', "PharmPass123!");
    await pPage.click('button[type="submit"]');
    await pPage.waitForTimeout(1000);
    await pPage.goto(`${FRONTEND_URL}/staff/pharmacy`, { waitUntil: "networkidle" });
    await pPage.waitForSelector("text=Pharmacy Worklist & Dispensing", { timeout: 15000 });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "01-pharmacy-dashboard.png"), fullPage: true });

    await pPage.click('a:has-text("Open Order")');
    await pPage.waitForURL(/\/staff\/pharmacy\/orders\//, { timeout: 15000 });
    await pPage.waitForSelector("text=Patient Handover Verification", { timeout: 15000 });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "05-prescription-details.png"), fullPage: true });

    await pPage.click('button:has-text("Confirm Patient Identity")');
    await pPage.waitForSelector("text=Verified via", { timeout: 15000 });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "04-patient-verification.png"), fullPage: true });

    const prepCheckboxes = pPage.locator('label:has-text("Prepared & verified") input[type="checkbox"]');
    const prepCount = await prepCheckboxes.count();
    for (let i = 0; i < prepCount; i += 1) {
      await prepCheckboxes.nth(i).check();
    }
    await pPage.click('button:has-text("Mark Ready for Collection")');
    await pPage.waitForSelector("text=Order marked ready for collection.", { timeout: 15000 });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "10-ready-for-collection.png"), fullPage: true });

    // Partial dispense 4 of 10
    const handoverInput = pPage.locator('label:has-text("Handover Now") input');
    await handoverInput.fill("4");
    await pPage.click('button:has-text("Confirm & Dispense")');
    await pPage.waitForSelector('button:has-text("Confirm Handover")', { timeout: 15000 });
    await pPage.click('button:has-text("Confirm Handover")');
    await pPage.waitForSelector("text=PARTIALLY_DISPENSED", { timeout: 15000 });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "11-partial-dispensing.png"), fullPage: true });

    const orderUrl = pPage.url();

    // 3. Second pharmacist opens same order, verifies remaining 6, completes dispensing
    const p2Page = await pharm2Ctx.newPage();
    await p2Page.goto(`${FRONTEND_URL}/staff`, { waitUntil: "networkidle" });
    await p2Page.fill('input[type="email"]', "pharmacist2@example.com");
    await p2Page.fill('input[type="password"]', "PharmPass123!");
    await p2Page.click('button[type="submit"]');
    await p2Page.waitForTimeout(1000);
    await p2Page.goto(orderUrl, { waitUntil: "networkidle" });
    await p2Page.waitForSelector("text=6.0000 tablets", { timeout: 15000 });
    await p2Page.click('button:has-text("Confirm & Dispense")');
    await p2Page.waitForSelector('button:has-text("Confirm Handover")', { timeout: 15000 });
    await p2Page.click('button:has-text("Confirm Handover")');
    await p2Page.waitForSelector("text=DISPENSED", { timeout: 15000 });
    await p2Page.screenshot({ path: path.join(ARTIFACTS_DIR, "12-completed-dispensing.png"), fullPage: true });

    // 4. Mobile pharmacy worklist screenshot
    const mPage = await mobileCtx.newPage();
    await mPage.goto(`${FRONTEND_URL}/staff`, { waitUntil: "networkidle" });
    await mPage.fill('input[type="email"]', "pharmacist1@example.com");
    await mPage.fill('input[type="password"]', "PharmPass123!");
    await mPage.click('button[type="submit"]');
    await mPage.waitForTimeout(1000);
    await mPage.goto(`${FRONTEND_URL}/staff/pharmacy`, { waitUntil: "networkidle" });
    await mPage.waitForSelector("text=Pharmacy Worklist & Dispensing", { timeout: 15000 });
    await mPage.screenshot({ path: path.join(ARTIFACTS_DIR, "15-pharmacy-mobile.png"), fullPage: true });

    console.log("PHASE 5 E2E PASSED");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
