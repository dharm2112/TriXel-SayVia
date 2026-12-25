import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const BASE_URL = process.env.E2E_BASE_URL || "http://127.0.0.1:3011";
const ARTIFACT_DIR = path.resolve(process.cwd(), "..", "test-artifacts-phase9-8");

fs.mkdirSync(ARTIFACT_DIR, { recursive: true });
const seenHashes = new Set();
const savedShots = [];

async function saveUniqueShot(page, name) {
  const buf = await page.screenshot({ fullPage: false });
  const hash = crypto.createHash("sha256").update(buf).digest("hex");
  if (seenHashes.has(hash)) return false;
  seenHashes.add(hash);
  fs.writeFileSync(path.join(ARTIFACT_DIR, name), buf);
  savedShots.push(name);
  return true;
}

function attachStrictErrorGuards(page, errors) {
  page.on("pageerror", (err) => errors.push(`pageerror [${page.url()}]: ${err.message}`));
  page.on("console", (msg) => {
    if (msg.type() !== "error") return;
    errors.push(`console.error [${page.url()}]: ${msg.text()}`);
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
    // 1. Reduced motion BEFORE initial navigation on /, /assistant, /kiosk, /track (zero React #418 hydration errors)
    const rmCtx = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      reducedMotion: "reduce",
    });
    const rmPage = await rmCtx.newPage();
    attachStrictErrorGuards(rmPage, errors);

    for (const [route, shot] of [
      ["/", "01-landing-1440-reduced.png"],
      ["/assistant", "02-assistant-1440-reduced.png"],
      ["/kiosk", "03-kiosk-1440-reduced.png"],
      ["/track", "04-track-1440.png"],
    ]) {
      await rmPage.goto(`${BASE_URL}${route}`, { waitUntil: "domcontentloaded" });
      await rmPage.waitForTimeout(700);
      await assertNoHorizontalOverflow(rmPage, `${route}@1440`);
      await saveUniqueShot(rmPage, shot);
    }
    await rmCtx.close();

    // 2. Responsive matrix on /, /assistant, /kiosk
    for (const [w, h] of [
      [1440, 900],
      [768, 1024],
      [390, 844],
      [320, 700],
    ]) {
      const ctx = await browser.newContext({ viewport: { width: w, height: h } });
      const p = await ctx.newPage();
      attachStrictErrorGuards(p, errors);
      for (const route of ["/", "/assistant", "/kiosk"]) {
        await p.goto(`${BASE_URL}${route}`, { waitUntil: "domcontentloaded" });
        await p.waitForTimeout(350);
        await assertNoHorizontalOverflow(p, `${route}@${w}x${h}`);
      }
      if (w === 390 || w === 320) {
        await p.goto(`${BASE_URL}/`, { waitUntil: "domcontentloaded" });
        await p.waitForTimeout(400);
        await saveUniqueShot(p, `05-landing-${w}x${h}.png`);
      }
      await ctx.close();
    }

    // 3. Authorized Admin Sign-In + Staff Portals (strict error guards, NO WS suppression)
    const staffCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const staffPage = await staffCtx.newPage();

    const staffEmail = process.env.E2E_ADMIN_EMAIL || "admin9@example.com";
    const staffPassword = process.env.E2E_ADMIN_PASSWORD || "AdminPass123!";
    await staffPage.goto(`${BASE_URL}/staff`, { waitUntil: "domcontentloaded" });
    await staffPage.locator("input#staff-login-email").fill(staffEmail);
    await staffPage.locator("input#staff-login-password").fill(staffPassword);
    const [loginResp] = await Promise.all([
      staffPage.waitForResponse((r) => r.url().includes("/api/v1/auth/login"), { timeout: 15000 }),
      staffPage.locator('button[type="submit"]').first().click(),
    ]);
    if (loginResp.status() !== 200) {
      throw new Error(`Staff login failed with status ${loginResp.status()}`);
    }

    // Attach strict guards right after login so any WS or 401/403/500 console error fails the run!
    attachStrictErrorGuards(staffPage, errors);

    // Verify GET /api/v1/admin/overview returns HTTP 200 on /staff/admin
    const [overviewResp] = await Promise.all([
      staffPage.waitForResponse((r) => r.url().includes("/api/v1/admin/overview") && r.request().method() === "GET", {
        timeout: 15000,
      }),
      staffPage.goto(`${BASE_URL}/staff/admin`, { waitUntil: "domcontentloaded" }),
    ]);
    if (overviewResp.status() !== 200) {
      throw new Error(`/api/v1/admin/overview returned HTTP ${overviewResp.status()}`);
    }
    await staffPage.waitForTimeout(700);
    await assertNoHorizontalOverflow(staffPage, "/staff/admin@1440");
    await saveUniqueShot(staffPage, "06-staff-admin.png");

    for (const [route, shot] of [
      ["/staff/appointments", "07-staff-appointments.png"],
      ["/staff/patients", "08-staff-patients.png"],
      ["/staff/inventory", "10-staff-inventory.png"],
      ["/staff/laboratory", "11-staff-laboratory.png"],
      ["/staff/billing", "12-staff-billing.png"],
    ]) {
      await staffPage.goto(`${BASE_URL}${route}`, { waitUntil: "domcontentloaded" });
      await staffPage.waitForTimeout(700);
      await assertNoHorizontalOverflow(staffPage, `${route}@1440`);
      await saveUniqueShot(staffPage, shot);
    }

    // Verify AI Admin Assistant live turn
    await staffPage.goto(`${BASE_URL}/staff/admin`, { waitUntil: "domcontentloaded" });
    await staffPage.waitForSelector('button:has-text("AI Admin Assistant")', { timeout: 10000 });
    await staffPage.click('button:has-text("AI Admin Assistant")');
    const copilotInput = staffPage.locator('input[placeholder="Ask SAYVIA AI Copilot..."]');
    await copilotInput.fill("Which department has the longest wait time?");
    await copilotInput.press("Enter");
    await staffPage.waitForSelector("text=get_department_wait_times", { timeout: 10000 });
    await saveUniqueShot(staffPage, "14-staff-admin-copilot.png");
    await staffCtx.close();

    // 4. Pharmacist Sign-In + /staff/pharmacy (proper RBAC role separation)
    const pharmCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const pharmPage = await pharmCtx.newPage();
    await pharmPage.goto(`${BASE_URL}/staff`, { waitUntil: "domcontentloaded" });
    await pharmPage.locator("input#staff-login-email").fill(process.env.E2E_PHARM_EMAIL || "pharm9@example.com");
    await pharmPage.locator("input#staff-login-password").fill(staffPassword);
    const [pharmLoginResp] = await Promise.all([
      pharmPage.waitForResponse((r) => r.url().includes("/api/v1/auth/login"), { timeout: 15000 }),
      pharmPage.locator('button[type="submit"]').first().click(),
    ]);
    if (pharmLoginResp.status() !== 200) {
      throw new Error(`Pharmacist login failed with status ${pharmLoginResp.status()}`);
    }
    attachStrictErrorGuards(pharmPage, errors);
    await pharmPage.goto(`${BASE_URL}/staff/pharmacy`, { waitUntil: "domcontentloaded" });
    await pharmPage.waitForTimeout(700);
    await assertNoHorizontalOverflow(pharmPage, "/staff/pharmacy@1440");
    await saveUniqueShot(pharmPage, "09-staff-pharmacy.png");
    await pharmCtx.close();

    if (errors.length > 0) {
      throw new Error(`Strict browser errors observed:\n${errors.join("\n")}`);
    }
    console.log(`Phase 9.8 Playwright verification passed. Unique screenshots: ${savedShots.length}`);
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
