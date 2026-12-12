import { chromium } from "playwright-core";

const edge = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const base = process.env.BASE_URL || "http://127.0.0.1:8184";
const out = process.env.OUT_DIR || ".anl4-runtime/ui";
const width = Number(process.env.VIEWPORT_W || "1600");
const height = Number(process.env.VIEWPORT_H || "1000");

const browser = await chromium.launch({ executablePath: edge, headless: true });
const page = await browser.newPage({ viewport: { width, height } });
const errors = [];
page.on("pageerror", (error) => errors.push(`page: ${error.message}`));
page.on("console", (message) => {
  if (message.type() === "error") errors.push(`console: ${message.text()}`);
});
page.on("response", (response) => {
  if (response.status() >= 400) errors.push(`http ${response.status()} ${response.url()}`);
});

const report = { tabs: [], errors, overflow: [] };
await page.goto(`${base}/app/`, { waitUntil: "networkidle" });
await page.waitForTimeout(2500);

const tabs = [
  ["topology", "Topology"],
  ["services", "Services"],
  ["map", "US map"],
  ["incidents", "Incidents"],
  ["deployments", "Deployments"],
  ["harnesses", "Harnesses"],
  ["inventory", "Inventory"],
  ["configuration", "Configuration"],
];
for (const [key, label] of tabs) {
  await page.getByRole("button", { name: new RegExp(`^${label}`) }).click();
  await page.waitForTimeout(key === "map" ? 6000 : 1200);
  await page.screenshot({ path: `${out}-${key}.png` });
  const metrics = await page.evaluate(() => ({
    docScroll: document.documentElement.scrollWidth,
    docClient: document.documentElement.clientWidth,
    viewScroll: document.querySelector(".content")?.scrollWidth ?? 0,
    viewClient: document.querySelector(".content")?.clientWidth ?? 0,
    text: (document.querySelector(".content")?.textContent || "").slice(0, 200),
  }));
  report.tabs.push({ key, ...metrics });
  if (metrics.docScroll > metrics.docClient + 2) report.overflow.push(key);
}

await page.goto(`${base}/`, { waitUntil: "networkidle" });
await page.waitForTimeout(1500);
await page.screenshot({ path: `${out}-classic.png` });
report.classic = await page.evaluate(() => ({
  title: document.title,
  text: (document.body.textContent || "").replace(/\s+/g, " ").slice(0, 260),
}));

console.log(JSON.stringify(report, null, 2));
await browser.close();