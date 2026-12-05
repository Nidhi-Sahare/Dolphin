const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const { chromium } = require("playwright");

async function main() {
  const [base, graphics = "webgl", capture] = process.argv.slice(2);
  const browser = await chromium.launch({
    executablePath: process.env.CAUSALTWIN_CHROMIUM,
    args: graphics === "canvas" ? ["--disable-webgl"] : ["--enable-unsafe-swiftshader", "--use-angle=swiftshader"],
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 }, acceptDownloads: true, reducedMotion: "reduce" });
    const errors = [];
    const requests = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("request", (request) => requests.push(request.url()));
    const get = (id) => page.locator("#" + id);
    const saved = {};
    for (const name of ["repair", "sensor"]) {
      saved[name] = await (await page.request.get(base + "/api/investigate/replay?case=" + name)).json();
    }
    const next = get("advance");
    const addBatch = async (click, caseId, index) => {
      const response = page.waitForResponse((item) => item.url().endsWith("/api/investigate/run"));
      await click();
      const result = await response;
      assert(result.ok());
      const body = await result.json();
      assert.equal(body.batch, index);
      assert.deepEqual(body.record, saved[caseId][index]);
      await page.locator("#investigation:enabled").waitFor();
      assert.equal(await get("stops").getByRole("button").count(), index + 1);
    };
    const exportReceipt = async () => {
      const pending = page.waitForEvent("download");
      await get("receipt-export").click();
      return JSON.parse(await fs.readFile(await (await pending).path(), "utf8"));
    };
    const outcome = () => get("outcome").innerText();
    const summary = () => get("batch-summary").innerText();

    await page.goto(base + "/");
    assert.equal(await page.getByRole("heading", { level: 1 }).innerText(), "Should you repair the bridge?");
    await page.locator('.overview-bridge[data-renderer="' + graphics + '"]').waitFor();
    const preview = get("overview-stops");
    for (const decision of ["Cannot assess", "Repair", "Defer"]) {
      await preview.getByRole("button", { name: decision, exact: true }).press("Enter");
      assert.match(await get("overview-result").innerText(), new RegExp(decision));
    }
    if (capture) await page.screenshot({ path: capture.replace(/\.png$/, "-overview.png") });
    await addBatch(() => page.getByRole("link", { name: /Explore the investigation/ }).press("Enter"), "repair", 0);
    await page.locator('[data-bridge][data-renderer="' + graphics + '"]').waitFor();
    assert.equal(await outcome(), "Cannot assess");
    assert.equal(await next.innerText(), "Apply next evidence batch");
    const beforeDouble = requests.length;
    await addBatch(() => next.dblclick(), "repair", 1);
    assert.equal(requests.length - beforeDouble, 1);
    assert.match(await summary(), /Correct sensor · 0\.50[\s\S]*Unresolved → No support[\s\S]*Recommendation unchanged/);
    await addBatch(() => next.press("Enter"), "repair", 2);
    await addBatch(() => next.click(), "repair", 3);
    assert.match(await get("trial-plot").innerText(), /Independent displacement[\s\S]*Intervention · 0\.928 → 0\.864 mm[\s\S]*Sham · 0\.928 → 0\.928 mm/);
    await addBatch(() => next.click(), "repair", 4);
    assert.equal(await outcome(), "Repair · dose 0.50");
    assert.match(await summary(), /Recommendation changed · Cannot assess → Repair · dose 0\.50/);
    assert.match(await get("bridge-snapshot").innerText(), /Repair 0\.50 · Supported/);
    const disclosure = await page.locator(".claim").boundingBox();
    for (const target of [get("outcome"), next, page.locator("[data-bridge] canvas"), get("dose-chart"), get("causal-graph")]) {
      const box = await target.boundingBox();
      assert(box.y >= 0 && box.y + box.height < disclosure.y);
    }
    if (capture) await page.screenshot({ path: capture });
    await addBatch(() => next.click(), "repair", 5);
    assert.equal(await outcome(), "Defer");
    assert.match(await summary(), /Repair 0\.50 link · Supported → Withdrawn/);
    assert.equal(await next.isEnabled(), false);

    const readRequests = requests.length;
    await get("stops").getByRole("button", { name: /Batch 5 · Repair/ }).press("Enter");
    assert.equal(await outcome(), "Repair · dose 0.50");
    await get("receipt-open").click();
    await page.getByText("What would change this decision?", { exact: true }).click();
    assert.match(await page.locator(".target-check-table").innerText(), /0\.750[\s\S]*0\.740/);
    await get("recheck-open").click();
    assert.match(await get("recheck-conclusion").innerText(), /Later planner recommendation\s+Defer/);
    const exported = await exportReceipt();
    assert.deepEqual(exported.original, saved.repair[4]);
    assert.deepEqual(exported.recorded_recheck, saved.repair[5].rechecks[0]);
    assert.deepEqual(exported.later_planner_decision, saved.repair[5].decision);
    await page.keyboard.press("Escape");
    assert.equal(requests.length, readRequests);

    await addBatch(() => get("investigation").selectOption("sensor"), "sensor", 0);
    assert.equal(await outcome(), "Cannot assess");
    for (let index = 1; index < saved.sensor.length; index++) {
      await addBatch(() => next.click(), "sensor", index);
      if (index === 2) {
        assert.equal(await outcome(), "Correct sensor · dose 1.00");
        assert.match(await get("trial-plot").innerText(), /Primary minus reference[\s\S]*Intervention · 0\.160 → 0\.005 mm[\s\S]*Sham · 0\.160 → 0\.160 mm/);
      }
    }
    assert.equal(await outcome(), "Correct sensor · dose 1.00");
    const beforeSwitch = requests.length;
    await get("investigation").selectOption("repair");
    await get("investigation").waitFor();
    assert.equal(await outcome(), "Defer");
    assert.equal(await get("stops").getByRole("button").count(), 6);
    assert.equal(requests.length, beforeSwitch);

    await addBatch(() => get("restart-run").click(), "repair", 0);
    assert.equal(await outcome(), "Cannot assess");
    await get("investigation").selectOption("sensor");
    assert.equal(await outcome(), "Correct sensor · dose 1.00");

    const savedResponse = page.waitForResponse((item) => item.url().endsWith("/replay?case=sensor"));
    await get("evidence-mode").selectOption("replay");
    assert((await savedResponse).ok());
    await page.getByRole("button", { name: "Matched trials" }).click();
    assert.equal(await outcome(), "Correct sensor · dose 1.00");
    assert.equal(await get("restart-run").isVisible(), false);
    await page.setViewportSize({ width: 320, height: 720 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 320);
    await page.getByRole("link", { name: "Planner lab" }).press("Enter");
    const bench = get("benchmark-result");
    await bench.getByRole("heading", { name: "Repair · dose 0.50" }).waitFor();
    assert.match(await bench.innerText(), /Modeled upper bound 0\.794 mm · Target 0\.794 mm/);
    await page.getByRole("button", { name: "0.793 mm" }).press("Enter");
    await bench.getByRole("heading", { name: "Cannot assess" }).waitFor();
    assert.match(await bench.innerText(), /Modeled upper bound 0\.794 mm · Target 0\.793 mm/);
    assert.equal(await get("condition-grid").locator("article").count(), 4);
    assert.match(await get("sham-result").innerText(), /No support/);
    await get("lab-receipt").getByText("Unroll saved Repair receipt").press("Enter");
    await get("lab-scrub").press("End");
    await get("lab-receipt").getByText("Support withdrawn", { exact: true }).waitFor();
    assert.match(await get("lab-receipt").innerText(), /0\.749 mm/);
    await get("lab-case").selectOption("sensor");
    assert.match(await get("lab-frozen").innerText(), /Correct sensor · dose 1\.00/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 320);
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.evaluate(() => window.scrollTo(0, 0));
    if (capture) await page.screenshot({ path: capture.replace(/\.png$/, "-lab.png") });
    assert.deepEqual(errors, []);
    console.log(graphics + ": Overview, both live cases, restart and isolation, preserved receipt and replay, lab threshold and 320 px");
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
