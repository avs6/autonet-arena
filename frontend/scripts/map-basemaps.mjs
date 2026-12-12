import { chromium } from "playwright-core";

const edge = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const browser = await chromium.launch({ executablePath: edge, headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
const errors = [];
page.on("console", (message) => {
  if (message.type() === "error") errors.push(message.text());
});
page.on("response", (response) => {
  if (response.status() >= 400) errors.push(`${response.status()} ${response.url()}`);
});
await page.goto("http://127.0.0.1:8184/app/", { waitUntil: "networkidle" });
await page.getByRole("button", { name: /^US map/ }).click();
await page.waitForTimeout(5000);
const select = page.getByLabel("Basemap");
for (const name of ["Dark", "Satellite", "Streets"]) {
  await select.selectOption({ label: name });
  await page.waitForTimeout(2500);
  await page.screenshot({ path: `.anl4-runtime/map-${name.toLowerCase()}.png` });
}
const markers = await page.evaluate(() => ({
  labels: document.querySelectorAll(".map-node-label.gnb").length,
  canvas: !!document.querySelector("canvas.maplibregl-canvas"),
}));
console.log(JSON.stringify({ markers, errors: errors.slice(0, 8) }, null, 2));
await browser.close();