/* Run with the local demo server and Playwright installed. */
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const { chromium } = require("playwright");

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.CAUSALTWIN_CHROMIUM || undefined });
  try {
    const page = await browser.newPage({ viewport: { width: 1260, height: 860 }, acceptDownloads: true });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(process.argv[2] || "http://127.0.0.1:8765");
    const request = (stage) => page.waitForResponse((response) =>
      response.url().endsWith("/api/transfer-replay") && response.request().postDataJSON().stage === stage);
    const check = page.getByRole("button", { name: "Run target-asset check" });

    async function stage(expected, perform) {
      const [response] = await Promise.all([request(expected), perform()]);
      const certificate = await response.json();
      assert(response.ok());
      await page.getByRole("heading", { name: certificate.decision.label, exact: true, level: 3 }).last().waitFor();
      await page.waitForFunction((value) => document.querySelector("#final-action").textContent === value &&
        document.querySelector("#investigation").getAttribute("aria-busy") === null &&
        !document.querySelector("#investigation").hidden, certificate.decision.label);
      assert.equal(await page.locator("#provisional-action").textContent(), certificate.initial.label);
      assert.equal(await page.locator("#initial-evidence article").count(), certificate.initial.evidence.length);
      assert.deepEqual(await page.locator("#transfer-reasons li").allTextContents(), certificate.transfer.reasons);
      if (certificate.target.observation) {
        const row = certificate.target.observation;
        assert.match(await page.locator("#target-evidence").textContent(), new RegExp(row.acquisition));
        const expectedReading = `Displacement ${row.before_mm.toFixed(3)} → ${row.after_mm.toFixed(3)} mm`;
        assert((await page.locator("#target-evidence").textContent()).includes(expectedReading));
      } else {
        assert.equal(await page.locator("#target-evidence article").count(), 0);
      }
      return certificate;
    }

    const initial = await stage("initial",
      () => page.getByRole("link", { name: "Transfer decision replay" }).click());
    assert.equal(initial.inputs.scenario, "consistent");
    assert.equal(initial.decision.action, "defer");
    const consistent = await stage("target", () => check.click());
    assert.equal(consistent.decision.action, "structural_intervention");
    assert.equal(await check.isDisabled(), true);
    const [download] = await Promise.all([
      page.waitForEvent("download"), page.getByRole("button", { name: "Download replay record" }).click(),
    ]);
    assert.deepEqual(JSON.parse(await fs.readFile(await download.path(), "utf8")), consistent);

    const reset = await stage("initial", () => page.getByRole("button", { name: "Reset replay" }).click());
    assert.deepEqual(reset, initial);
    await page.route("**/api/transfer-replay", (route) => route.fulfill({
      status: 503, contentType: "application/json", body: '{"error":"unavailable"}',
    }), { times: 1 });
    await check.click();
    await page.getByRole("status").filter({ hasText: "The previous result is still displayed" }).waitFor();
    assert.equal(await page.locator("#final-action").textContent(), initial.decision.label);
    assert.equal(await page.locator("#target-evidence article").count(), 0);
    assert.deepEqual(await stage("target", () => check.click()), consistent);

    for (const [scenario, reason] of [
      ["conflict", "target attainment conflicts with bench efficacy"],
      ["unresolved", "pilot displacement reduction unresolved at declared uncertainty"],
    ]) {
      await stage("initial", () => page.locator("#transfer-scenario").selectOption(scenario));
      const target = await stage("target", () => check.click());
      assert.equal(target.decision.action, "defer");
      assert.deepEqual(target.transfer.reasons, [reason]);
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await page.locator("#target-evidence summary").click();
    assert.equal(await page.locator("#target-evidence details").getAttribute("open"), "");
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    assert.deepEqual(errors, []);
    console.log("Headless transfer replay passed: three scenarios, both stages, backend evidence parity, download, reset, repeat, error recovery and narrow layout.");
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
