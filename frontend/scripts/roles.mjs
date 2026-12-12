import { chromium } from "playwright-core";

const BASE = process.env.ARENA_URL ?? "http://127.0.0.1:8187";
const EDGE = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";

async function createUser(name, role) {
  const response = await fetch(`${BASE}/api/auth/users`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-ANL4-Console": "1" },
    body: JSON.stringify({ name, role }),
  });
  if (!response.ok) throw new Error(`create ${name}: ${response.status} ${await response.text()}`);
  return response.json();
}

async function inspect(browser, token) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.addInitScript(value => localStorage.setItem("arenaToken", value), token);
  await page.goto(`${BASE}/app/`, { waitUntil: "networkidle", timeout: 60000 });
  await page.waitForSelector(".map-canvas canvas", { timeout: 30000 });
  await page.waitForTimeout(2500);
  const actions = await page.locator(".top-actions").innerText();
  const addButton = page.locator('button:has-text("Add gNodeB here")');
  const addDisabled = await addButton.isDisabled().catch(() => null);
  let writeStatus = null;
  try {
    writeStatus = await page.evaluate(async value => {
      const response = await fetch("/api/assurance/kill-switch", {
        method: "POST",
        headers: { Authorization: `Bearer ${value}`, "Content-Type": "application/json" },
        body: JSON.stringify({ engage: false }),
      });
      return response.status;
    }, token);
  } catch {
    writeStatus = "error";
  }
  await page.getByRole("button", { name: "Configuration" }).click();
  await page.waitForSelector("iframe.config-frame", { timeout: 10000 });
  const frame = await page.locator("iframe.config-frame").getAttribute("src");
  const panel = page.frameLocator("iframe.config-frame");
  const configPanels = {
    settings: await panel.locator("#settings-form").count(),
    labProfiles: await panel.locator("#lab-profiles").count(),
    faultLibrary: await panel.locator("#fault-library").count(),
  };
  await page.close();
  return {
    roleLine: actions.split("\n").map(line => line.trim()).filter(Boolean),
    addDisabled,
    writeStatus,
    configFrame: frame,
    configPanels,
  };
}

let browser;
try {
  browser = await chromium.launch({
    executablePath: EDGE,
    headless: true,
    args: ["--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist", "--no-sandbox"],
  });
  const suffix = Date.now().toString().slice(-6);
  const viewer = await createUser(`viewer-${suffix}`, "viewer");
  const operator = await createUser(`operator-${suffix}`, "operator");
  console.log("viewer", await inspect(browser, viewer.token));
  console.log("operator", await inspect(browser, operator.token));
} finally {
  if (browser) await browser.close();
}