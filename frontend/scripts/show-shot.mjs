import { chromium } from "playwright-core";

const edge = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const url = process.env.SHOW_URL || "http://127.0.0.1:8190/show";
const out = process.env.SHOT || ".anl4-runtime/show-wall.png";
const wait = Number(process.env.WAIT_MS || "20000");
const width = Number(process.env.VIEWPORT_W || "1920");
const height = Number(process.env.VIEWPORT_H || "1080");

const browser = await chromium.launch({ executablePath: edge, headless: true });
const page = await browser.newPage({ viewport: { width, height } });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
page.on("console", (message) => {
  if (message.type() === "error") errors.push(message.text());
});
await page.goto(url, { waitUntil: "networkidle" });
await page.waitForTimeout(wait);
const fps = await page.evaluate(() => new Promise((resolve) => {
  let frames = 0;
  const start = performance.now();
  function tick(now) {
    frames += 1;
    if (now - start < 4000) requestAnimationFrame(tick);
    else resolve(Math.round((frames * 1000) / (now - start) * 10) / 10);
  }
  requestAnimationFrame(tick);
}));
await page.screenshot({ path: out });
const title = await page.title();
const steps = await page.locator("#steps li.current b").allTextContents();
console.log(JSON.stringify({ title, viewport: `${width}x${height}`, fps, current: steps, errors }));
await browser.close();