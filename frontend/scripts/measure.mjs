import { chromium } from "playwright-core";

const BASE = process.env.ARENA_URL ?? "http://127.0.0.1:8187";
const EDGE = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
const SHOT = process.env.SHOT ?? "m6-map.png";

async function loadScenario(name) {
  const summary = await (await fetch(`${BASE}/api/inventory/summary`)).json();
  const revision = summary.revision;
  const response = await fetch(`${BASE}/api/inventory/scenarios/${name}/load`, {
    method: "POST",
    headers: { "X-ANL4-Console": "1", "If-Match": `"${revision}"` },
  });
  if (!response.ok) {
    throw new Error(`load ${name} failed: ${response.status} ${await response.text()}`);
  }
  return revision;
}

let browser;
try {
  await loadScenario("server-national");
  browser = await chromium.launch({
    executablePath: EDGE,
    headless: true,
    args: ["--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist", "--no-sandbox"],
  });
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  page.on("console", message => {
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("response", response => {
    if (response.status() === 404) errors.push(`404 ${response.url()}`);
  });
  await page.goto(`${BASE}/app/`, { waitUntil: "networkidle", timeout: 60000 });
  await page.waitForSelector(".map-canvas canvas", { timeout: 30000 });
  await page.waitForTimeout(5000);
  const counts = await page.evaluate(async () => (await (await fetch("/api/map")).json()).counts);
  const fps = await page.evaluate(() => new Promise(resolve => {
    let frames = 0;
    const start = performance.now();
    function tick(now) {
      frames += 1;
      if (now - start < 5000) requestAnimationFrame(tick);
      else resolve(frames / ((now - start) / 1000));
    }
    requestAnimationFrame(tick);
  }));
  await page.screenshot({ path: SHOT });
  console.log(JSON.stringify({ fps: Number(fps.toFixed(1)), counts, errors: errors.slice(0, 8) }, null, 2));
} finally {
  if (browser) await browser.close();
  try {
    await loadScenario("dev-small");
  } catch (error) {
    console.error("restore failed:", String(error));
  }
}