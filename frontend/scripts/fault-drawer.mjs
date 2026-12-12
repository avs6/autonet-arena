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
await page.waitForTimeout(500);
const defaultTarget = await page.locator(".fault-drawer select").first().inputValue();
await page.screenshot({ path: ".anl4-runtime/fault-drawer.png" });
await page.getByRole("button", { name: "Close" }).click();
await page.waitForTimeout(300);
await page.locator(".gnb-block").nth(1).click();
await page.waitForTimeout(500);
const presetTarget = await page.locator(".fault-drawer select").first().inputValue();
const open = await page.locator(".fault-drawer").count();
console.log(JSON.stringify({ defaultTarget, presetTarget, open, errors }, null, 2));
await browser.close();