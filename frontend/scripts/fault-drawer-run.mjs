import { chromium } from "playwright-core";

const edge = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const browser = await chromium.launch({ executablePath: edge, headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
const errors = [];
page.on("console", (message) => {
  if (message.type() === "error") errors.push(message.text());
});
await page.goto("http://127.0.0.1:8184/app/", { waitUntil: "networkidle" });
await page.waitForTimeout(1200);
await page.getByRole("button", { name: /^Inject fault/ }).click();
await page.getByRole("button", { name: "Inject now" }).click();
await page.waitForSelector(".active-fault", { timeout: 15000 });
const active = await page.locator(".active-fault").count();
const label = await page.locator(".active-fault").first().textContent();
await page.screenshot({ path: ".anl4-runtime/fault-drawer-active.png" });
await page.waitForTimeout(2500);
const mapState = await page.evaluate(async () => {
  const response = await fetch("/api/map");
  const data = await response.json();
  return data.entities.filter((entity) => entity.kind === "gnb")
    .map((entity) => ({ id: entity.id, status: entity.status, healthy: entity.healthy }));
});
await page.locator(".active-fault button").first().click();
await page.waitForTimeout(12000);
const left = await page.locator(".active-fault").count();
const finalMap = await page.evaluate(async () => {
  const response = await fetch("/api/map");
  const data = await response.json();
  return data.entities.filter((entity) => entity.kind === "gnb")
    .map((entity) => ({ id: entity.id, status: entity.status }));
});
console.log(JSON.stringify({ active, label: label?.trim(), mapState, left, finalMap, errors }, null, 2));
await browser.close();