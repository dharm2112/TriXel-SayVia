import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const FRONTEND_URL = "http://127.0.0.1:3000";
const ARTIFACTS_DIR = path.resolve("..", "test-artifacts-phase4-5");
for (const sub of ["patient", "doctor", "prescriptions", "mobile"]) {
  fs.mkdirSync(path.join(ARTIFACTS_DIR, sub), { recursive: true });
}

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

function writeSyntheticSpeechWav(filePath) {
  const sampleRate = 16000;
  const durationSec = 1.2;
  const numSamples = Math.floor(sampleRate * durationSec);
  const buffer = Buffer.alloc(44 + numSamples * 2);
  buffer.write("RIFF", 0);
  buffer.writeUInt32LE(36 + numSamples * 2, 4);
  buffer.write("WAVE", 8);
  buffer.write("fmt ", 12);
  buffer.writeUInt32LE(16, 16);
  buffer.writeUInt16LE(1, 20);
  buffer.writeUInt16LE(1, 22);
  buffer.writeUInt32LE(sampleRate, 24);
  buffer.writeUInt32LE(sampleRate * 2, 28);
  buffer.writeUInt16LE(2, 32);
  buffer.writeUInt16LE(16, 34);
  buffer.write("data", 36);
  buffer.writeUInt32LE(numSamples * 2, 40);
  for (let i = 0; i < numSamples; i++) {
    const t = i / sampleRate;
    const env = Math.max(0, Math.sin(2 * Math.PI * 3.5 * t));
    const sig = 0.45 * env * (Math.sin(2 * Math.PI * 220 * t) + 0.5 * Math.sin(2 * Math.PI * 510 * t));
    buffer.writeInt16LE(Math.max(-32767, Math.min(32767, Math.round(sig * 32767))), 44 + i * 2);
  }
  fs.writeFileSync(filePath, buffer);
}

async function main() {
  const wavPath = path.join(ARTIFACTS_DIR, "doctor", "fake-mic.wav");
  writeSyntheticSpeechWav(wavPath);

  const executablePath = findChromeExecutable();
  const browser = await chromium.launch({
    headless: true,
    ...(executablePath ? { executablePath } : {}),
    args: [
      "--use-fake-device-for-media-stream",
      "--use-fake-ui-for-media-stream",
      `--use-file-for-fake-audio-capture=${wavPath}`,
    ],
  });

  const patientCtx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const mobileCtx = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const doctorCtx = await browser.newContext({ viewport: { width: 1366, height: 900 }, permissions: ["microphone"] });
  const otherDoctorCtx = await browser.newContext({ viewport: { width: 1280, height: 800 } });

  try {
    // 1. Landing & Kiosk (Desktop + Mobile)
    const pPage = await patientCtx.newPage();
    await pPage.goto(`${FRONTEND_URL}/`, { waitUntil: "networkidle" });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "patient", "01-landing.png"), fullPage: true });
    await pPage.goto(`${FRONTEND_URL}/kiosk`, { waitUntil: "networkidle" });
    await pPage.screenshot({ path: path.join(ARTIFACTS_DIR, "patient", "02-kiosk.png"), fullPage: true });

    const mPage = await mobileCtx.newPage();
    await mPage.goto(`${FRONTEND_URL}/kiosk`, { waitUntil: "networkidle" });
    await mPage.screenshot({ path: path.join(ARTIFACTS_DIR, "mobile", "01-kiosk-mobile.png"), fullPage: true });

    // 2. Assigned Doctor login, consultation, microphone-emulated dictation, Rx approval & PDF
    const dPage = await doctorCtx.newPage();
    await dPage.goto(`${FRONTEND_URL}/staff`, { waitUntil: "networkidle" });
    await dPage.fill('input[type="email"]', "doctor@example.com");
    await dPage.fill('input[type="password"]', "DoctorPass123!");
    await dPage.click('button[type="submit"]');
    await dPage.waitForTimeout(1000);
    await dPage.goto(`${FRONTEND_URL}/staff/doctor`, { waitUntil: "networkidle" });
    await dPage.waitForSelector("text=Doctor Schedule & Live Queue", { timeout: 15000 });
    await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "doctor", "01-dashboard.png"), fullPage: true });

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

    // Exercise real MediaRecorder push-to-talk start & stop with emulated microphone
    await dPage.click('button:has-text("Start Dictation")');
    await dPage.waitForSelector('button:has-text("Stop")', { timeout: 5000 });
    await dPage.waitForTimeout(700);
    await dPage.click('button:has-text("Stop")');
    // Wait for either transcript result or expected VOICE_PROVIDER_NOT_CONFIGURED alert (if Sarvam key absent)
    await dPage.waitForSelector('button:has-text("Start Dictation")', { timeout: 15000 });
    await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "doctor", "02-after-mic-dictation.png"), fullPage: true });

    // Review/edit transcript, extract structured draft, apply to note & Rx draft
    const transcriptBox = dPage.locator("textarea").first();
    await transcriptBox.fill(
      "Chief complaint persistent cough for 4 days. Diagnosis acute bronchitis. Tab Fictional Med B 500 mg BD for 5 days after food."
    );
    await dPage.click('button:has-text("Extract Structured Draft")');
    await dPage.waitForSelector("text=Review Extracted Fields", { timeout: 15000 });
    await dPage.click('button:has-text("Apply Selected to Note & Rx Draft")');
    await dPage.waitForSelector("text=Applied fields:", { timeout: 15000 });

    // Approve prescription
    await dPage.click('button:has-text("Review & Approve Rx")');
    await dPage.waitForSelector('button:has-text("Approve & Issue Prescription")', { timeout: 15000 });
    const ackCheckbox = dPage.locator('label:has-text("I have reviewed and acknowledge the clinical warnings above") input[type="checkbox"]');
    if (await ackCheckbox.isVisible().catch(() => false)) {
      await ackCheckbox.check();
    }
    await dPage.click('button:has-text("Approve & Issue Prescription")');
    await dPage.waitForSelector("text=Status: APPROVED", { timeout: 15000 });
    await dPage.screenshot({ path: path.join(ARTIFACTS_DIR, "prescriptions", "01-approved-rx.png"), fullPage: true });

    // Capture patient_id from encounter API to test unrelated doctor rejection
    const patientId = await dPage.evaluate(async () => {
      const encId = window.location.pathname.split("/").pop();
      const hid = "11111111-1111-4111-8111-111111111111";
      const enc = await fetch(`/api/v1/doctor/encounters/${encId}`, {
        credentials: "include",
        headers: { "X-Hospital-ID": hid },
      }).then((r) => r.json());
      return enc.patient_id;
    });

    // 3. Unrelated doctor login & verify 403 rejection on first doctor's patient medical file
    const oPage = await otherDoctorCtx.newPage();
    await oPage.goto(`${FRONTEND_URL}/staff`, { waitUntil: "networkidle" });
    await oPage.fill('input[type="email"]', "otherdoctor@example.com");
    await oPage.fill('input[type="password"]', "DoctorPass123!");
    await oPage.click('button[type="submit"]');
    await oPage.waitForTimeout(1000);
    await oPage.goto(`${FRONTEND_URL}/staff/doctor/patients/${patientId}`, { waitUntil: "networkidle" });
    await oPage.waitForSelector('[role="alert"]', { timeout: 15000 });
    await oPage.screenshot({ path: path.join(ARTIFACTS_DIR, "doctor", "03-unrelated-doctor-denied.png"), fullPage: true });

    console.log("PHASE 4.5 E2E PASSED");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
