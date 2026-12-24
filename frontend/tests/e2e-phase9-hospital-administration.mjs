import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const BASE_URL = process.env.E2E_BASE_URL || "http://127.0.0.1:3000";
const API_BASE = process.env.API_BASE_URL || "http://127.0.0.1:8000";
const ARTIFACT_DIR = path.resolve(process.cwd(), "..", "test-artifacts-phase9");

fs.mkdirSync(ARTIFACT_DIR, { recursive: true });
const seenHashes = new Set();

async function saveUniqueShot(page, name) {
  const buf = await page.screenshot({ fullPage: false });
  const hash = crypto.createHash("sha256").update(buf).digest("hex");
  if (seenHashes.has(hash)) return;
  seenHashes.add(hash);
  fs.writeFileSync(path.join(ARTIFACT_DIR, name), buf);
}

async function loginStaff(page, email, password) {
  await page.goto(`${BASE_URL}/staff`, { waitUntil: "domcontentloaded" });
  const emailInput = page.locator("input#staff-login-email");
  await emailInput.waitFor({ timeout: 15000 });
  await emailInput.fill(email);
  await page.locator("input#staff-login-password").fill(password);
  await page.locator('button[type="submit"]').first().click();
  await page.waitForSelector("text=Admin Console", { timeout: 15000 });
  await page.goto(`${BASE_URL}/staff/admin`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector('h1:has-text("Operations Overview")', { timeout: 15000 });
}

async function main() {
  const browser = await chromium.launch({ headless: true });
  try {
    // 1. Admin Desktop (1440x900)
    const adminCtx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const adminPage = await adminCtx.newPage();
    await loginStaff(adminPage, "admin9@example.com", "AdminPass123!");
    await adminPage.waitForSelector("text=Unique Patients", { timeout: 10000 });
    await saveUniqueShot(adminPage, "01-admin-overview.png");

    // 2. Department management
    await adminPage.click('button:has-text("Departments")');
    await adminPage.fill('input[placeholder="Department Name *"]', "Endocrinology");
    await adminPage.fill('input[placeholder="Description *"]', "Hormone & Metabolic Care");
    await adminPage.click('button:has-text("Create Department")');
    await adminPage.waitForSelector('strong:has-text("Endocrinology")', { timeout: 10000 });
    await saveUniqueShot(adminPage, "02-departments.png");

    // 3. Doctor management
    await adminPage.click('button:has-text("Doctors")');
    await adminPage.waitForSelector("text=Doctor Directory", { timeout: 10000 });
    await saveUniqueShot(adminPage, "03-doctors.png");

    // 4. Employees & Roles
    await adminPage.click('button:has-text("Employees & Roles")');
    await adminPage.fill('input[placeholder="Email *"]', "newstaff9@example.com");
    await adminPage.fill('input[placeholder="Full Name *"]', "Nurse Priya");
    await adminPage.fill('input[placeholder="Initial Password *"]', "StaffPass123!");
    await adminPage.click('button:has-text("Onboard Staff")');
    await adminPage.waitForSelector("text=Nurse Priya", { timeout: 10000 });
    await saveUniqueShot(adminPage, "04-employees-roles.png");

    // 5. Shifts & Leave
    await adminPage.click('button:has-text("Shifts & Leave")');
    await adminPage.fill('input[placeholder="Leave reason *"]', "Annual wellness leave");
    await adminPage.click('button:has-text("Submit Leave Request")');
    await adminPage.waitForSelector("text=Annual wellness leave", { timeout: 10000 });
    await saveUniqueShot(adminPage, "05-shifts-leave.png");

    // 6. Financial, Pharmacy, Laboratory, Alerts, Audit, Reports
    await adminPage.click('button:has-text("Financial Analytics")');
    await adminPage.waitForSelector("text=Financial Management Analytics", { timeout: 10000 });
    await saveUniqueShot(adminPage, "06-financial-analytics.png");

    await adminPage.click('button:has-text("Pharmacy & Inventory")');
    await adminPage.waitForSelector("text=Pharmacy & Inventory Analytics", { timeout: 10000 });
    await saveUniqueShot(adminPage, "07-pharmacy-inventory.png");

    await adminPage.click('button:has-text("Laboratory Analytics")');
    await adminPage.waitForSelector("text=Laboratory Operational Analytics", { timeout: 10000 });
    await saveUniqueShot(adminPage, "08-laboratory-analytics.png");

    await adminPage.click('button:has-text("Alert Center")');
    await adminPage.click('button:has-text("Sync Alerts")');
    await adminPage.waitForSelector("text=Administrative Alert Center", { timeout: 10000 });
    await saveUniqueShot(adminPage, "09-alert-center.png");

    await adminPage.click('button:has-text("Audit History")');
    await adminPage.waitForSelector("text=admin.department.saved", { timeout: 10000 });
    await saveUniqueShot(adminPage, "10-audit-history.png");

    await adminPage.click('button:has-text("Reports & Exports")');
    await adminPage.click('button:has-text("Generate Export")');
    await adminPage.waitForSelector("text=Download", { timeout: 10000 });
    await saveUniqueShot(adminPage, "11-reports-exports.png");

    // 7. AI Admin Assistant (EN + HI)
    await adminPage.click('button:has-text("AI Admin Assistant")');
    await adminPage.fill('input[placeholder*="Ask about patient visits"]', "How many patients visited today?");
    await adminPage.click('button:has-text("Ask Assistant")');
    await adminPage.waitForSelector("text=unique patients", { timeout: 10000 });
    await saveUniqueShot(adminPage, "12-ai-assistant.png");

    // 8. Hospital Settings preview + save
    await adminPage.click('button:has-text("Hospital Settings")');
    await adminPage.click('button:has-text("Preview Impact")');
    await adminPage.waitForSelector("text=Future booked appointments", { timeout: 10000 });
    await saveUniqueShot(adminPage, "13-hospital-settings.png");

    // 9. Mobile layout verification (390x844) -> zero horizontal overflow
    const mobCtx = await browser.newContext({ viewport: { width: 390, height: 844 } });
    const mobPage = await mobCtx.newPage();
    await loginStaff(mobPage, "admin9@example.com", "AdminPass123!");
    await mobPage.waitForSelector("text=Unique Patients", { timeout: 10000 });
    const overflow = await mobPage.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    if (overflow) throw new Error("Mobile admin layout has horizontal overflow at 390px!");
    await saveUniqueShot(mobPage, "14-mobile-admin-overview.png");

    // Verify Diagnostic Resources page loads cleanly
    await adminPage.goto(`${BASE_URL}/staff/laboratory`, { waitUntil: "networkidle" });
    await adminPage.click('button:has-text("Resources & Calendar")');
    await adminPage.waitForSelector("text=Diagnostic Resources & Capacity", { timeout: 10000 });
    await saveUniqueShot(adminPage, "15-diagnostic-resources-calendar.png");

    console.log(`Phase 9 E2E passed cleanly. Unique screenshots saved: ${seenHashes.size}`);
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
