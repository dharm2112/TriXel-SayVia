import { chromium } from "playwright";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const FRONTEND_URL = "http://127.0.0.1:3000";
const ARTIFACTS_DIR = path.resolve("..", "test-artifacts-phase4");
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

  try {
    const dPage = await doctorCtx.newPage();

    // 1. Doctor login & open seeded Doctor Workspace
    await dPage.goto(`${FRONTEND_URL}/staff`, { waitUntil: "networkidle" });
    await dPage.fill('input[type="email"]', "doctor@example.com");
    await dPage.fill('input[type="password"]', "DoctorPass123!");
    await dPage.click('button[type="submit"]');
    await dPage.waitForSelector("text=Doctor Workspace", { timeout: 15000 }).catch(async () => {
      await dPage.goto(`${FRONTEND_URL}/staff/doctor`, { waitUntil: "networkidle" });
    });
    await dPage.goto(`${FRONTEND_URL}/staff/doctor`, { waitUntil: "networkidle" });
    await dPage.waitForSelector("text=Doctor Schedule & Live Queue", { timeout: 15000 });
    await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "01-doctor-dashboard.png"), fullPage: true });

    // 2. Call next if needed, then start consultation for the verified patient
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
    await dPage.waitForSelector("text=AI-Assisted Doctor Dictation", { timeout: 15000 });
    await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "02-consultation-dictation.png"), fullPage: true });

    // 3. Enter editable transcript, extract structured draft, and apply to note & Rx draft
    const transcriptBox = dPage.locator("textarea").first();
    await transcriptBox.fill(
      "Chief complaint persistent cough for 4 days. Diagnosis acute bronchitis. Tab Demo Medication A 500 mg BD for 5 days after food."
    );
    await dPage.click('button:has-text("Extract Structured Draft")');
    await dPage.waitForSelector("text=Review Extracted Fields", { timeout: 15000 });
    await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "03-dictation-extracted.png"), fullPage: true });

    await dPage.click('button:has-text("Apply Selected to Note & Rx Draft")');
    await dPage.waitForSelector("text=Applied fields:", { timeout: 15000 });

    // 4. Review & Approve Prescription + verify status becomes APPROVED
    await dPage.waitForSelector('button:has-text("Review & Approve Rx")', { timeout: 15000 });
    await dPage.click('button:has-text("Review & Approve Rx")');
    await dPage.waitForSelector('button:has-text("Approve & Issue Prescription")', { timeout: 15000 });
    await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "04-prescription-review-modal.png"), fullPage: true });

    const ackCheckbox = dPage.locator('label:has-text("I have reviewed and acknowledge the clinical warnings above") input[type="checkbox"]');
    if (await ackCheckbox.isVisible().catch(() => false)) {
      await ackCheckbox.check();
    }
    await dPage.click('button:has-text("Approve & Issue Prescription")');
    await dPage.waitForSelector("text=Status: APPROVED", { timeout: 15000 });
    await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "05-prescription-approved.png"), fullPage: true });

    // 5. Verify PDF download endpoint returns %PDF bytes in browser context
    const pdfOk = await dPage.evaluate(async () => {
      const url = window.location.pathname;
      const encId = url.split("/").pop();
      const hid = "11111111-1111-4111-8111-111111111111";
      const list = await fetch(`/api/v1/doctor/encounters/${encId}/prescriptions`, {
        credentials: "include",
        headers: { "X-Hospital-ID": hid },
      }).then((r) => r.json());
      if (!list.length) return false;
      const pdfRes = await fetch(`/api/v1/doctor/prescriptions/${list[0].prescription_id}/pdf`, {
        credentials: "include",
        headers: { "X-Hospital-ID": hid },
      });
      const buf = new Uint8Array(await pdfRes.arrayBuffer());
      return pdfRes.ok && buf[0] === 0x25 && buf[1] === 0x50 && buf[2] === 0x44 && buf[3] === 0x46;
    });
    assert.equal(pdfOk, true, "Expected valid %PDF response from prescription PDF endpoint");

    console.log("PHASE 4 E2E PASSED");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
