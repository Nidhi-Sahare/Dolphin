/* Local headless browser check. Run against the demo server with Playwright installed. */
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const { chromium } = require("playwright");

async function main() {
  const browser = await chromium.launch({
    executablePath: process.env.CAUSALTWIN_CHROMIUM || undefined,
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1260, height: 860 }, acceptDownloads: true });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const target = process.argv[2] || "http://127.0.0.1:8765";
    await page.goto(target);
    async function recommendation(expected) {
      await page.getByRole("heading", {name: expected, exact: true, level: 2}).waitFor();
      assert.equal(await page.locator("#decision").textContent(), expected);
    }
    await recommendation("Correct sensor gain");
    await page.locator("#scenario").selectOption("structural");
    await recommendation("Restore spring stiffness");
    await page.locator("#efficacy").fill("20");
    await page.getByRole("button", {name: "Recalculate"}).click();
    await recommendation("Defer and request evidence");
    assert.match(await page.locator("#reason").textContent(), /different actions/);
    await page.getByRole("button", {name: "Previous"}).click();
    assert.match(await page.locator("#step-number").textContent(), /After evidence/);
    await page.getByRole("button", {name: "Next"}).click();
    assert.match(await page.locator("#step-number").textContent(), /Decision/);
    const [download] = await Promise.all([
      page.waitForEvent("download"), page.getByRole("button", {name: "Download trace"}).click()
    ]);
    const trace = JSON.parse(await fs.readFile(await download.path(), "utf8"));
    assert.equal(trace.replay.decision, "defer");
    assert.equal(trace.inputs.efficacy, .20);
    assert.equal(trace.replay.alternatives.sensor_correction.predictions.clean_displacement_mm.delta.mean, 0);
    await page.locator("#scenario").selectOption("sensor");
    await recommendation("Correct sensor gain");
    const available = page.locator("#evidence input");
    await available.nth(0).uncheck();
    await page.waitForFunction(() => document.querySelector("#evidence input")?.checked === false &&
      !document.querySelector("#results").hidden);
    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    assert.deepEqual(errors, []);
    console.log("Headless browser passed: scenarios, evidence exclusion, changed assumption, replay, download and narrow layout.");
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
