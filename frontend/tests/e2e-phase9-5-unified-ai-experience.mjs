import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const BASE_URL = process.env.E2E_BASE_URL || "http://127.0.0.1:3000";
const ARTIFACT_DIR = path.resolve(process.cwd(), "..", "test-artifacts-phase9-5");

fs.mkdirSync(ARTIFACT_DIR, { recursive: true });
const seenHashes = new Set();

async function saveUniqueShot(page, name) {
  const buf = await page.screenshot({ fullPage: false });
  const hash = crypto.createHash("sha256").update(buf).digest("hex");
  if (seenHashes.has(hash)) return;
  seenHashes.add(hash);
  fs.writeFileSync(path.join(ARTIFACT_DIR, name), buf);
}

function attachErrorGuards(page, errors) {
  page.on("pageerror", (err) => errors.push(`pageerror [${page.url()}]: ${err.message}`));
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      const text = msg.text();
      // Ignore expected unauthenticated /auth/me check on /staff login screen, WS proxy on :3000/:3011, and RBAC 403 when admin visits doctor/pharmacy portals
      if (text.includes("status of 401") || text.includes("status of 403") || text.includes("ws/queue")) return;
      errors.push(`console.error [${page.url()}]: ${text}`);
    }
  });
}

async function assertNoHorizontalOverflow(page, label) {
  const overflow = await page.evaluate(() => {
    return document.documentElement.scrollWidth > window.innerWidth + 2;
  });
  if (overflow) {
    throw new Error(`Horizontal overflow detected on ${label}`);
  }
}

async function main() {
  const browser = await chromium.launch({ headless: true });
  const errors = [];

  try {
    // 1. Desktop Landing + Reduced Motion Check
    const desktopCtx = await browser.newContext({
      viewport: { width: 1440, height: 900 },
    });
    const page = await desktopCtx.newPage();
    attachErrorGuards(page, errors);

    await page.goto(`${BASE_URL}/`, { waitUntil: "domcontentloaded" });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.waitForTimeout(800);
    await assertNoHorizontalOverflow(page, "landing-desktop");
    await saveUniqueShot(page, "01-landing-desktop-reduced-motion.png");

    // 2. Assistant Page Desktop
    await page.goto(`${BASE_URL}/assistant`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(800);
    await assertNoHorizontalOverflow(page, "assistant-desktop");
    await saveUniqueShot(page, "02-assistant-desktop.png");

    // 3. Kiosk Page Desktop
    await page.goto(`${BASE_URL}/kiosk`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(800);
    await assertNoHorizontalOverflow(page, "kiosk-desktop");
    await saveUniqueShot(page, "03-kiosk-desktop.png");

    // 4. Staff Admin Unified AI Copilot
    const staffEmail = process.env.E2E_ADMIN_EMAIL || "admin9@example.com";
    const staffPassword = process.env.E2E_ADMIN_PASSWORD || "AdminPass123!";
    await page.goto(`${BASE_URL}/staff`, { waitUntil: "domcontentloaded" });
    const emailInput = page.locator("input#staff-login-email");
    await emailInput.waitFor({ timeout: 15000 });
    await emailInput.fill(staffEmail);
    await page.locator("input#staff-login-password").fill(staffPassword);
    const [loginResp] = await Promise.all([
      page.waitForResponse((r) => r.url().includes("/api/v1/auth/login"), { timeout: 15000 }),
      page.locator('button[type="submit"]').first().click(),
    ]);
    if (loginResp.status() !== 200) {
      throw new Error(`Staff login failed with status ${loginResp.status()}: ${await loginResp.text()}`);
    }
    await page.goto(`${BASE_URL}/staff/admin`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector('h1:has-text("Operations Overview")', { timeout: 15000 });

    await page.click('button:has-text("AI Admin Assistant")');
    await page.waitForSelector('text=SAYVIA Unified Admin Copilot', { timeout: 10000 });
    const copilotInput = page.locator('input[placeholder="Ask SAYVIA AI Copilot..."]');
    await copilotInput.fill("Which department has the longest wait time?");
    await copilotInput.press("Enter");
    await page.waitForSelector('text=get_department_wait_times', { timeout: 10000 });
    await saveUniqueShot(page, "04-admin-unified-copilot.png");

    // 4b. Verify all staff copilot portal routes & /track load cleanly without pageerror/overflow
    for (const staffPath of [
      "/staff/appointments",
      "/staff/doctor",
      "/staff/pharmacy",
      "/staff/inventory",
      "/staff/laboratory",
      "/staff/billing",
      "/track",
    ]) {
      await page.goto(`${BASE_URL}${staffPath}`, { waitUntil: "domcontentloaded" });
      await page.waitForTimeout(500);
      await assertNoHorizontalOverflow(page, staffPath);
    }
    await desktopCtx.close();

    // 5. Multi-Viewport Responsive Checks (1280, 1024, 768, 390, 360)
    for (const [w, h, tag] of [
      [1280, 800, "1280"],
      [1024, 768, "1024"],
      [768, 1024, "768"],
      [390, 844, "390"],
      [360, 780, "360"],
    ]) {
      const mCtx = await browser.newContext({ viewport: { width: w, height: h } });
      const mPage = await mCtx.newPage();
      attachErrorGuards(mPage, errors);
      await mPage.goto(`${BASE_URL}/`, { waitUntil: "domcontentloaded" });
      await mPage.waitForTimeout(600);
      await assertNoHorizontalOverflow(mPage, `landing-${tag}`);
      if (tag === "390" || tag === "360" || tag === "768") {
        await saveUniqueShot(mPage, `05-landing-viewport-${tag}.png`);
      }
      await mCtx.close();
    }

    if (errors.length > 0) {
      throw new Error(`Console/page errors observed:\n${errors.join("\n")}`);
    }
    console.log("Phase 9.5 E2E unified AI experience verified successfully.");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
