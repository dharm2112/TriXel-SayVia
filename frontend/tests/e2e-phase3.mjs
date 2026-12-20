import { chromium } from "playwright";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const FRONTEND_URL = "http://127.0.0.1:3000";
const BACKEND_URL = "http://127.0.0.1:8000";
const ARTIFACTS_DIR = path.resolve("..", "test-artifacts");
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

  const patientCtx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const staffCtx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const doctorCtx = await browser.newContext({ viewport: { width: 1366, height: 860 } });

  try {
    const pPage = await patientCtx.newPage();
    const sPage = await staffCtx.newPage();
    const dPage = await doctorCtx.newPage();

    // 1. Verify Kiosk loads cleanly
    await pPage.goto(`${FRONTEND_URL}/kiosk`, { waitUntil: "networkidle" });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "01-kiosk-home.png"), fullPage: true });

    // 2. Book appointment via backend API as receptionist/staff context & verify receipt + tracking in browser
    await sPage.goto(`${FRONTEND_URL}/staff`, { waitUntil: "networkidle" });
    await sPage.fill('input[type="email"]', "reception@example.com");
    await sPage.fill('input[type="password"]', "StaffPass123!");
    await sPage.click('button[type="submit"]');
    try {
      await sPage.waitForSelector('button:has-text("Live Queue")', { timeout: 15000 });
    } catch (e) {
      console.error("STAFF_BODY_ON_FAIL:", (await sPage.locator("body").innerText()).slice(0, 500));
      throw e;
    }
    await sPage.click('button:has-text("Live Queue")');
    await sPage.waitForSelector("text=Live Queue & Check-in Control", { timeout: 15000 });
    await sPage.screenshot({ path: path.join(ARTIFACTS_DIR, "05-staff-queue.png"), fullPage: true });

    // Fetch seeded doctor & slot via staff browser session cookies
    const bookingResult = await sPage.evaluate(async () => {
      const hid = "11111111-1111-4111-8111-111111111111";
      const opts = await fetch("/api/v1/staff/appointment-options", {
        credentials: "include",
        headers: { "X-Hospital-ID": hid },
      }).then((r) => r.json());
      const doc = opts.doctors[0];
      const today = new Date().toISOString().slice(0, 10);
      const slots = await fetch(`/api/v1/staff/appointment-slots?date=${today}&doctor_id=${doc.doctor_id}`, {
        credentials: "include",
        headers: { "X-Hospital-ID": hid },
      }).then((r) => r.json());
      const csrf = document.cookie
        .split("; ")
        .find((c) => c.startsWith("voicecare_csrf="))
        ?.split("=")[1] ?? "";
      const pat = await fetch("/api/v1/staff/patients", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, "X-Hospital-ID": hid },
        body: JSON.stringify({
          full_name: "Browser E2E Patient",
          date_of_birth: "1991-06-15",
          gender: "female",
          mobile_number: "+919876590011",
        }),
      }).then((r) => r.json());

      const appt = await fetch("/api/v1/staff/appointments", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, "X-Hospital-ID": hid },
        body: JSON.stringify({
          patient_id: pat.patient_id,
          department_id: doc.department_id,
          doctor_id: doc.doctor_id,
          slot_id: slots[0].slot_id,
        }),
      }).then((r) => r.json());
      const reissue = await fetch(`/api/v1/staff/appointments/${appt.appointment_id}/reissue-tracking`, {
        method: "POST",
        credentials: "include",
        headers: { "X-CSRF-Token": csrf, "X-Hospital-ID": hid },
      }).then((r) => r.json());
      return { pat, appt: { ...appt, ...reissue }, doc };
    });

    assert.ok(bookingResult.appt.tracking_reference, "Expected tracking_reference");
    assert.ok(bookingResult.appt.tracking_secret, "Expected tracking_secret");

    // 3. Open /track in patient browser context, exchange credentials, check in, capture desktop/mobile/Gujarati screenshots
    await pPage.goto(`${FRONTEND_URL}/track`, { waitUntil: "networkidle" });
    await pPage.fill("#track-ref", bookingResult.appt.tracking_reference);
    await pPage.fill("#track-secret", bookingResult.appt.tracking_secret);
    await pPage.click('button[type="submit"]');
    await pPage.waitForSelector("text=Visit progress", { timeout: 15000 });

    // Self check-in button
    const checkInBtn = pPage.locator("button", { hasText: "Check in now" });
    if (await checkInBtn.isVisible()) {
      await checkInBtn.click();
      await pPage.waitForTimeout(800);
    } else {
      // If outside 120m window, staff overrides check-in
      await sPage.evaluate(async (apptId) => {
        const csrf = document.cookie.split("; ").find((c) => c.startsWith("voicecare_csrf="))?.split("=")[1] ?? "";
        await fetch(`/api/v1/staff/queue/check-in/${apptId}`, {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, "X-Hospital-ID": "11111111-1111-4111-8111-111111111111" },
          body: JSON.stringify({ allow_override: true, override_reason: "E2E browser check-in" }),
        });
      }, bookingResult.appt.appointment_id);
      await pPage.click('button:has-text("Refresh")');
      await pPage.waitForTimeout(600);
    }
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "02-tracking-waiting.png"), fullPage: true });

    // Gujarati localization screenshot
    await pPage.click('button:has-text("ગુ")');
    await pPage.waitForSelector("text=તમારો ટોકન");
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "04-tracking-gujarati.png"), fullPage: true });
    await pPage.click('button:has-text("EN")');

    // Mobile tracking layout screenshot
    await pPage.setViewportSize({ width: 390, height: 844 });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "03-tracking-mobile.png"), fullPage: true });
    await pPage.setViewportSize({ width: 1280, height: 800 });

    // 4. Doctor logs in -> /staff/doctor -> Call Next -> Start Consultation -> Draft Save + Refresh Recovery -> Complete
    await dPage.goto(`${FRONTEND_URL}/staff`, { waitUntil: "networkidle" });
    await dPage.fill('input[type="email"]', "doctor@example.com");
    await dPage.fill('input[type="password"]', "DoctorPass123!");
    await dPage.click('button[type="submit"]');
    await dPage.waitForSelector("text=Open Doctor Workspace", { timeout: 15000 }).catch(async () => {
      console.error("DOC_BODY_ON_LOGIN:", (await dPage.locator("body").innerText()).slice(0, 500));
    });
    await dPage.goto(`${FRONTEND_URL}/staff/doctor`, { waitUntil: "networkidle" });
    await dPage.waitForSelector("text=Doctor Schedule", { timeout: 15000 });
    await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "06-doctor-dashboard.png"), fullPage: true });

    // Call Next
    await dPage.click('button:has-text("Call Next")');
    await dPage.waitForSelector('button:has-text("Start Consultation")', { timeout: 15000 });
    await dPage.click('button:has-text("Start Consultation")');
    await dPage.waitForURL(/\/staff\/doctor\/consultation\//, { timeout: 15000 });
    await dPage.waitForSelector("#field-chief_complaint", { timeout: 15000 });

    // Enter notes & save draft
    await dPage.fill("#field-chief_complaint", "E2E sore throat and mild fever");
    await dPage.fill("#field-assessment", "Acute viral pharyngitis");
    await dPage.click('button:has-text("Save Draft")');
    await dPage.waitForSelector("text=Saved", { timeout: 10000 });

    // Refresh page and verify draft recovery!
    await dPage.reload({ waitUntil: "networkidle" });
    await dPage.waitForSelector("text=v2", { timeout: 15000 });
    await dPage.waitForSelector("#field-chief_complaint", { timeout: 15000 });
    const recoveredVal = await dPage.inputValue("#field-chief_complaint");
    assert.equal(recoveredVal, "E2E sore throat and mild fever");
    await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "07-consultation-workspace.png"), fullPage: true });

    // Review & Complete Consultation
    await dPage.click('button:has-text("Review & Complete")');
    await dPage.waitForSelector('button:has-text("Confirm & Complete Consultation")', { timeout: 10000 });
    await dPage.click('button:has-text("Confirm & Complete Consultation")');
    await dPage.waitForSelector("text=Finalized (Immutable)", { timeout: 15000 });

    // View full medical file
    await dPage.goto(`${FRONTEND_URL}/staff/doctor/patients/${bookingResult.pat.patient_id}`, { waitUntil: "networkidle" });
    await dPage.waitForSelector("text=Longitudinal Consultation Timeline", { timeout: 15000 });
    await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "08-patient-medical-file.png"), fullPage: true });

    // 5. Verify patient tracker shows Completed, then sign out
    await pPage.click('button:has-text("Refresh")');
    await pPage.waitForSelector("text=Consultation completed", { timeout: 15000 });
    await pPage.click('button:has-text("Clear & Sign Out")');
    await pPage.waitForSelector("#track-ref", { timeout: 10000 });

    console.log("PLAYWRIGHT_E2E_SUCCESS");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error("PLAYWRIGHT_E2E_FAILED:", err);
  process.exit(1);
});
